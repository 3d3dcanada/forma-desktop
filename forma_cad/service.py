"""GaryCAD CAD service: serves the studio and answers it, on this computer only. The parts are document.py's; asking a
model for one is nim's.

Run:  ./.venv/bin/python -m forma_cad.service   (PORT via GARY_CAD_PORT, default 4193)

Routes: docs/CONTRACT.md describes them, routes.py says what each POST takes.
"""
from __future__ import annotations

import base64
import copy
import functools
import json
import os
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.request
import zlib
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from forma_cad import catalogue, document, events, exchange, kernel, lettering, makers, online, printers, sheets, slicers, stop  # noqa: E402
from forma_cad.capabilities import CAPABILITIES  # noqa: E402
from forma_cad.errors import InputError, OpError, OpTimeout  # noqa: E402
from forma_cad.paths import DATA_ROOT, LIBRARY_ROOT, PROJECTS_ROOT, library_parts  # noqa: E402
from forma_cad.routes import ROUTES, check_body  # noqa: E402

from forma_cad.contract import measure_shape, measure_mesh, result_payload

# These need the CAD kernel, which loads in the background after the port is open (kernel.py).
geometry, ops, regen, scene = map(kernel.Late, kernel.MODULES)


def Project(root: str, name: str) -> scene.Project:
    return scene.Project(root, name)


# What has to wait for it. Everything else is answered from the first moment.
KERNEL_GETS = {"/forma/blueprint", "/forma/blueprint/preview", "/forma/download"}
# The document routes wait for it themselves, and only when they have something to build.
NO_KERNEL_POSTS = {path for path in ROUTES if path.startswith("/forma/document/")} | {
    "/forma/check", "/forma/ai/trellis", "/forma/provider/key"}
EVENTS_KEEP_ALIVE_S = 15
EVENTS_LOOK_S = 1       # how often an open window looks for a change made by another program

HOST = "0.0.0.0" if online.ON else "127.0.0.1"      # in the container only the Worker in front of it can reach it
PORT = int(os.environ.get("GARY_CAD_PORT", "4193"))

# The studio, built (npm run export), served from here so that app and API share one origin.
SKETCHFORGE_DIST = os.path.join(GARY_ROOT, "studio", "apps", "web", "out")

# CORS: only the studio origins. Same-origin (served from this service) needs no
# CORS at all; the dev server is allowed explicitly: Next on 3000/3001, which fetches the parts
# library + STEP/STL bytes cross-origin during development.
ALLOWED_ORIGINS = {
    o.strip() for o in os.environ.get(
        "GARY_CAD_ORIGINS",
        f"http://127.0.0.1:{PORT},http://localhost:{PORT},"
        "http://127.0.0.1:3000,http://localhost:3000,"
        "http://127.0.0.1:3001,http://localhost:3001",
    ).split(",") if o.strip()
}
# Mutating POSTs require this header. A cross-origin page cannot set a custom
# header without a CORS preflight, which we reject for disallowed origins — so
# this blocks drive-by CSRF from any site the user happens to be visiting.
CLIENT_HEADER = "X-Forma-Client"
CLIENT_TOKEN = "forma-studio"

# DATA_ROOT / PROJECTS_ROOT come from forma_cad.paths — the one place the writable root
# is defined, so no module can re-derive it and land back on the read-only install tree.
_PROJECT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}")
_IMPORT_NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,120}")
_IMPORT_EXTS = {".stl", ".step", ".stp", ".glb", ".gltf"}
MAX_IMPORT_BYTES = 100_000_000          # sent as it is or packed with gzip; Cloudflare lets no more through at once
MAX_IMPORT_UNPACKED = 250_000_000       # five million triangles of an STL: what a lighter copy can still be made from
MAX_IMPORT_BODY_BYTES = MAX_IMPORT_BYTES * 4 // 3 + (1 << 20)    # the same file as base64 in JSON
MAX_IMPORT_FACES = 600  # editable-import ceiling; see _feature_import (WO-80)

# Return full tracebacks in HTTP 500 bodies only when explicitly debugging —
# otherwise they leak local filesystem paths and code structure to the client.
# The traceback is always written to the server log regardless.
DEBUG = os.environ.get("GARY_CAD_DEBUG", "").lower() in ("1", "true", "yes")


def _friendly_op_error(msg: str) -> str:
    """Turn raw OpError messages into human-readable sentences."""
    lower = msg.lower()
    if "fillet" in lower and "radius" in lower:
        return "That fillet radius is too large for this edge — try a smaller size."
    if "chamfer" in lower and "distance" in lower:
        return "That chamfer size is too large for this edge — try a smaller value."
    if "shell" in lower and "thickness" in lower:
        return "That shell thickness is too large for this body — try a smaller value."
    if "prism of face failed" in lower:
        return "Could not push/pull that face — it may not be planar. Try a different face."
    if "left no solid" in lower and "cut" in lower:
        return ("Nothing would be left: the bodies you subtract cover the whole first body. "
                "Move or resize them so part of it remains.")
    if "left no solid" in lower and "common" in lower:
        return "These bodies do not overlap, so they have no shared part to keep."
    if "boolean" in lower:
        return "Could not combine these shapes — try a different size or position."
    return msg


def _failure(exc: OpError) -> dict:
    """The reply for a refused or failed operation: what happened, and what to do about it. A
    message that came with its own hint is already written for a person; a raw kernel one is not."""
    if exc.hint or isinstance(exc, InputError):
        failure = {"ok": False, "kind": exc.kind, "error": str(exc)}
        return {**failure, "hint": exc.hint} if exc.hint else failure
    return {"ok": False, "kind": exc.kind, "error": _friendly_op_error(str(exc))}


def _unpacked(data: bytes) -> bytes:
    unpacker = zlib.decompressobj(31)
    try:
        whole = unpacker.decompress(data, MAX_IMPORT_UNPACKED)
    except zlib.error:
        raise InputError("the file did not arrive whole", hint="Open it again.") from None
    if unpacker.unconsumed_tail:
        raise InputError(f"this file is larger than {MAX_IMPORT_UNPACKED // 1_000_000} MB, and that is the most GaryCAD opens",
                         hint="Save it with fewer triangles where it was made.")
    if not unpacker.eof:
        raise InputError("the file did not arrive whole", hint="Open it again.")
    return whole


def _other_than_meant(measured: dict, meant: dict) -> str:
    """What a model said its part would measure, beside what it measures."""
    def told(size, volume):
        return " and ".join(filter(None, [" x ".join(f"{value:g}" for value in size) + " mm" if size else "",
                                          f"{volume:,.0f} mm\u00b3" if volume else ""]))
    return f"The model meant {told(meant.get('bbox'), meant.get('volume')) or 'something else'}. It came out as {told(measured['size'], measured['volume'])}."


def _whole(query: dict, name: str) -> int | None:
    text = query.get(name, [None])[0]
    if text is None:
        return None
    if not re.fullmatch(r"\d{1,12}", text):
        raise InputError(f"{name} must be a whole number, not {text!r}")
    return int(text)


def _decoded(text, name: str) -> bytes:
    try:
        return base64.b64decode(text or "", validate=True)
    except ValueError as exc:
        raise InputError(f"{name} is not base64") from exc


def _server_error(handler, exc):
    tb = traceback.format_exc()
    sys.stderr.write("[garycad] 500: " + tb + "\n")
    payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if DEBUG:
        payload["trace"] = tb
    handler._json(500, payload)


def safe_project(name) -> str:
    """Validate a client-supplied project name and guarantee it stays under
    projects/. Rejects path traversal, slashes, dots, and overlong names."""
    name = (name or "").strip()
    if not _PROJECT_RE.fullmatch(name):
        raise ValueError(f"invalid project name: {name!r}")
    target = os.path.realpath(os.path.join(PROJECTS_ROOT, name))
    if target != os.path.join(PROJECTS_ROOT, name) and not target.startswith(PROJECTS_ROOT + os.sep):
        raise ValueError(f"project escapes projects root: {name!r}")
    return name


_STEM_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}")


def safe_stem(name) -> str:
    """Validate a file stem (a DXF/PDF/STEP basename without its extension).

    A project holds several sheets — an arm, a saddle, a pivot section, an assembly — and each has
    to be addressable on its own, so the stem arrives from the client as `name=`. (`sheet=` is
    already taken: on /forma/blueprint it means the paper size.) Same traversal rules as
    safe_project. Empty means "whichever file is first", the old behaviour.
    """
    name = (name or "").strip()
    if not name:
        return ""
    if not _STEM_RE.fullmatch(name) or ".." in name:
        raise ValueError(f"invalid name: {name!r}")
    return name


def _ollama() -> str:
    from nim.providers import ollama_url
    return ollama_url()


def _ollama_already_loaded(model: str) -> bool:
    """Is Ollama already holding THIS model on the card?

    Ollama keeps a model resident after a turn (its keep_alive), so the second chat turn asked the
    governor for another 4.5 GB while 5.5 GB of the card was held by the very model it was about to
    reuse — and was refused with "not enough GPU memory" for a request that needs no new memory at
    all. One turn worked and every one after it failed until the model timed out.
    """
    try:
        with urllib.request.urlopen(f"{_ollama()}/api/ps", timeout=3) as response:
            running = json.loads(response.read().decode("utf-8")).get("models") or []
    except Exception:  # noqa: BLE001 — no Ollama, or it did not answer: fall through to the gate
        return False
    wanted = (model or "").strip().lower()
    return any(str(entry.get("name", "")).strip().lower() == wanted for entry in running)


def _ollama_gpu_gate(model: str) -> tuple[bool, str]:
    """Refuse local generation unless the shared-GPU governor approves it."""
    if _ollama_already_loaded(model):
        log = f"GPU gate: {model} is already resident in Ollama — no new allocation needed"
        print(f"[garycad ollama] {log}", flush=True)
        return True, log
    need_mb = 7000 if any(size in model.lower() for size in ("9b", "14b", "32b")) else 4500
    runtime = os.environ.get("GARY_ORA_RUNTIME") or os.path.expanduser("~/.local/bin/ora-runtime")
    gate_executable = os.environ.get("GARY_ORA_GATE") or os.path.expanduser("~/ora-runtime/bin/ora-can-i-start")
    if not (os.path.exists(runtime) or os.path.exists(gate_executable)
            or os.environ.get("GARY_ORA_RUNTIME") or os.environ.get("GARY_ORA_GATE")):
        log = "GPU gate: this computer has none, so Ollama decides by itself"
        print(f"[garycad ollama] {log}", flush=True)
        return True, log
    try:
        summary = subprocess.run(
            [runtime, "status", "--summary"], capture_output=True, text=True, timeout=5,
        )
        gate = subprocess.run(
            [gate_executable, "--need-mb", str(need_mb)],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, "GPU gate unavailable: it did not answer. Start ora-runtime, or use another model." \
            if isinstance(exc, subprocess.TimeoutExpired) else f"GPU gate unavailable: {exc.strerror}"
    gate_lines = (gate.stdout or gate.stderr).strip().splitlines()
    log = f"GPU gate: {summary.stdout.strip()} | {gate_lines[0] if gate_lines else 'no gate output'}"
    print(f"[garycad ollama] {log}", flush=True)
    return gate.returncode == 0, log


@functools.lru_cache(maxsize=1)
def _agent_setup() -> str:
    """The line that connects a person's agent apps to the GaryCAD that is running."""
    from forma_mcp import launch
    words = [*launch.command(), "setup"]
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)


def _blueprint_dirs(project_dir: str) -> list[str]:
    """Current output folder first, followed by the pre-DXF library folder."""
    return [path for path in (
        os.path.join(project_dir, "DXF"), os.path.join(project_dir, "blueprints"),
    ) if os.path.isdir(path)]


_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json",
    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
    ".woff2": "font/woff2", ".map": "application/json",
    # the SketchForge-based studio ships wasm kernels (occt, manifold) + module js
    ".wasm": "application/wasm", ".mjs": "text/javascript; charset=utf-8",
    ".txt": "text/plain; charset=utf-8", ".jpg": "image/jpeg", ".webp": "image/webp",
}


# ---------------------------------------------------------------------------
# scene payload
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# op dispatch
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    @classmethod
    def _studio_version(cls):
        """The app's version, as the user would name it in a bug report.

        The Tauri shell passes GARY_APP_VERSION (its own bundle version) — that is the number
        on the installer and on the downloads page, so it is the number the update check and
        the feedback mail must both speak. "dev" where there is no shell.
        """
        return os.environ.get("GARY_APP_VERSION") or "dev"

    server_version = "forma-cad/0.9.0"
    answered = threading.Event()     # set once the first request has its reply; see main()

    def end_headers(self):
        # HTTP/1.0 closes after each answer. Said out loud, because GaryCAD online asks again at once, and would
        # use the line that is just closing: "Network connection lost", for a change that was never made.
        self.send_header("Connection", "close")
        super().end_headers()
        Handler.answered.set()

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin and origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", f"Content-Type, {CLIENT_HEADER}")

    def _json(self, status, payload):
        body = json.dumps(result_payload(payload, status=status), allow_nan=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # client navigated away / cancelled mid-response — expected, not an error
            self.close_connection = True

    def _binary(self, status, data, content_type, cache_control="no-store", saved_as=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if cache_control:
                self.send_header("Cache-Control", cache_control)
            if saved_as:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(saved_as)}")
            self._cors()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError as exc:
            raise ValueError("Content-Length must be a nonnegative integer") from exc
        if length < 0:
            raise ValueError("Content-Length must be a nonnegative integer")
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("request body must be valid JSON") from exc
        if not isinstance(body, dict):
            raise ValueError("request body must be a JSON object")
        return body

    def log_request(self, code="-", size="-"):
        if not online.ON:       # an address holds the name of the project, and online the log is not the member's own
            super().log_request(code, size)

    def log_message(self, fmt, *args):
        sys.stderr.write("[garycad] " + (fmt % args) + "\n")

    def log_error(self, fmt, *args):
        # Client-disconnect mid-response (BrokenPipe / connection reset) is normal
        # when a browser navigates away — don't spew a scary traceback for it.
        msg = fmt % args if args else fmt
        if "Broken pipe" in msg or "Connection reset" in msg or "closed connection" in msg.lower():
            return
        self.log_message("error: %s", msg)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # -- GET ------------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        q = parse_qs(parsed.query)
        project = q.get("project", [None])[0]
        try:
            online.check(path)
            if path in KERNEL_GETS:
                with events.request(project):
                    kernel.wait()
                    if project and os.path.isfile(os.path.join(PROJECTS_ROOT, safe_project(project), "scene.json")):
                        self._write_step(project)
            if path == "/forma/health":
                from nim import providers
                # A local provider that is switched off must not hold up the answer.
                status = providers.status(timeout=0.3)
                eff_name = status["effective"]
                eff_prov = providers.resolve(eff_name)
                self._json(200, {
                    "ok": True,
                    "service": "forma-cad",
                    "kernel": kernel.state(),
                    "agentSetup": None if online.ON else _agent_setup(),
                    "version": self._studio_version(),
                    "contractVersion": CAPABILITIES.version,
                    "result": status,
                    "effective_provider": eff_name,
                    "is_local": not eff_prov.get("is_cloud", True),
                })
            elif path == "/forma/events":
                self._stream_events(document.open_document(project))
            elif path == "/forma/document":
                with events.request(project):
                    self._json(200, document.open_document(project).read(_whole(q, "rev")))
            elif path == "/forma/history":
                self._json(200, document.open_document(project).history())
            elif path == "/forma/body/mesh":
                preview = q.get("preview", [None])[0]
                with events.request(project):
                    data = document.open_document(project).mesh(q.get("body", [""])[0], _whole(q, "rev"),
                                                                q.get("quality", ["fine"])[0], preview)
                self._binary(200, data, "application/octet-stream",
                             "no-store" if preview else "public, max-age=31536000, immutable")
            elif path == "/forma/check":
                from forma_cad import checks
                self._json(200, checks.job(project, q.get("job", [""])[0]))
            elif path == "/forma/documents":
                self._json(200, document.listing())
            elif path == "/forma/document/files":
                self._json(200, document.files(project))
            elif path == "/forma/document/file":
                data, name = document.exported(project, q.get("name", [""])[0])
                self._binary(200, data, "application/octet-stream", saved_as=name)
            elif path == "/forma/document/picture":
                picture = os.path.join(PROJECTS_ROOT, safe_project(project), "picture.png")
                if os.path.isfile(picture):
                    with open(picture, "rb") as f:
                        self._binary(200, f.read(), "image/png")
                else:
                    self._json(404, {"ok": False, "kind": "not_found", "error": "this project has no picture yet"})
            elif path == "/forma/capabilities":
                # shallow-copy before filtering: to_dict() returns the contract's
                # internal cache, which must not be mutated
                d = dict(CAPABILITIES.to_dict())
                d["capabilities"] = [c for c in d["capabilities"] if c["name"] not in ("set_key",)]
                self._json(200, d)
            elif path == "/forma/blueprint":
                self._handle_blueprint(q)
            elif path == "/forma/blueprint/preview":
                self._handle_blueprint_preview(q)
            elif path == "/forma/download":
                self._handle_download(q)
            elif online.ON and path == "/forma/online/picture":
                self._binary(200, online.picture(project), "image/png")
            elif online.ON and path == "/forma/online/projects":
                self._json(200, online.stamps())
            elif online.ON and path == "/forma/online/project":
                self._send_project(project)
            elif path == "/forma/config":
                printer, found = printers.find(), slicers.installed()
                self._json(200, {
                    "ok": True,
                    "online": online.ON,
                    "bed": {"x": printer["size"][0], "y": printer["size"][1], "majorMm": 50, "minorMm": 10},
                    "printer": printer,
                    "printers": printers.listed(),
                    "slicer": {"name": found[0]["name"]} if found else None,
                    "slicers": [one["name"] for one in found],
                    "snapDefaultMm": 1.0,
                    "clearanceMm": printers.CLEARANCE_MM,
                    "maxImportBytes": MAX_IMPORT_BYTES, "maxImportUnpacked": MAX_IMPORT_UNPACKED,
                })
            elif path == "/forma/makers":
                self._json(200, {"ok": True, "makers": makers.listed()})
            elif path == "/forma/library":
                self._json(200, self._library_index())
            elif path.startswith("/forma/fonts/"):
                data = lettering.typeface(path.removeprefix("/forma/fonts/").removesuffix(".ttf"))
                self._binary(200, data, "font/ttf", "public, max-age=86400") if data else self._json(404, {"ok": False, "error": "GaryCAD has no such letters"})
            elif path == "/forma/parametric/catalog":
                self._json(200, {"ok": True, "templates": catalogue.PARAMETRIC_CATALOG})
            elif path == "/forma/ollama/models":
                try:
                    with urllib.request.urlopen(f"{_ollama()}/api/tags", timeout=2) as response:
                        data = json.loads(response.read())
                    models = [item.get("name") for item in data.get("models", []) if item.get("name") and "embed" not in item.get("name", "")]
                    self._json(200, {"ok": True, "models": models})
                except Exception as e:
                    self._json(200, {"ok": False, "models": [], "error": f"Local Ollama unavailable: {e}"})
            elif path == "/forma/printer/status":
                self._printer_status()
            elif not path.startswith("/forma/"):
                self._serve_static(path)
            else:
                self._json(404, {"ok": False, "error": f"no route {path}"})
        except OpError as e:
            self._json({"not_found": 404, "bad_input": 400}.get(e.kind, 200), _failure(e))
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            _server_error(self, e)

    def _stream_events(self, doc: document.Document) -> None:
        """Server-sent events for one open window: `hello`, then every change as it is made."""
        listener, rev = doc.listen()
        quiet = 0
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self._cors()
            self.end_headers()
            self.close_connection = True
            self._send_event("hello", {"rev": rev})
            while not listener.dropped or not listener.queue.empty():
                happened = listener.next(EVENTS_LOOK_S)
                if happened:
                    self._send_event(*happened)
                    quiet = 0
                    continue
                doc.refresh()
                quiet += EVENTS_LOOK_S
                if quiet >= EVENTS_KEEP_ALIVE_S:
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
                    quiet = 0
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass   # the window closed
        finally:
            listener.close()

    def _send_project(self, project) -> None:
        packed = online.pack(project)
        try:
            with open(packed, "rb") as file:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-tar")
                self.send_header("Content-Length", str(os.path.getsize(packed)))
                self.end_headers()
                shutil.copyfileobj(file, self.wfile, 1 << 20)
        finally:
            os.unlink(packed)

    def _send_event(self, event: str, data: dict) -> None:
        self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
        self.wfile.flush()

    # -- POST -----------------------------------------------------------------
    def do_POST(self):
        path = urlparse(self.path).path
        # CSRF guard: all mutating routes require the studio client header. A
        # cross-origin page can't set it without a preflight we'd reject.
        if self.headers.get(CLIENT_HEADER) != CLIENT_TOKEN:
            self._json(403, {"ok": False, "error": "forbidden: missing studio client header"})
            return
        try:
            online.check(path)
            if online.ON and path == "/forma/online/project":
                name = parse_qs(urlparse(self.path).query).get("project", [None])[0]
                self._json(200, online.unpack(name, self.rfile, int(self.headers.get("Content-Length", 0) or 0)))
                return
            if path == "/forma/document/import":
                # base64-in-JSON is ~33% bigger than the source file; check before
                # reading so an oversized upload doesn't get fully buffered first.
                # Close the connection rather than trying to keep it alive with an
                # unread body still sitting in the socket.
                length = int(self.headers.get("Content-Length", 0) or 0)
                if length > MAX_IMPORT_BODY_BYTES:
                    self.close_connection = True
                    self._json(413, {"ok": False, "error": f"file too large (max {MAX_IMPORT_BYTES // 1_000_000} MB)"})
                    return
                if self.headers.get("Content-Type", "").startswith("application/octet-stream"):
                    self._import_file(length)
                    return
            body = self._read_body()
            check_body(path, body)
            with events.request(body.get("project"), body.get("actor") or "person", body.get("label") or ""):
                self._post(path, body)
        except document.Conflict as e:
            self._json(409, {**_failure(e), "rev": e.rev})
        except OpTimeout as e:
            # op exceeded its time budget -> history untouched; report cleanly
            # (must be checked before OpError, since OpTimeout is a subclass)
            self._json(200, {"ok": False, "error": str(e), "kind": "op_timeout"})
        except OpError as e:
            # geometry op failed -> history untouched (we never committed); report cleanly
            self._json(200, _failure(e))
        except ValueError as e:
            self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            _server_error(self, e)

    def _import_file(self, length: int) -> None:
        """A file as it is, its name and project in the address. `packed=gzip` for one the window made smaller for the way."""
        given = {key: values[0] for key, values in parse_qs(urlparse(self.path).query).items()}
        packed, data = given.pop("packed", None), self.rfile.read(length)
        if "mm" in given:
            try:
                given["mm"] = float(given["mm"])
            except ValueError:
                pass                                 # check_body says it
        check_body("/forma/document/import", given)
        if packed:
            data = _unpacked(data)
        with events.request(given.get("project"), given.get("actor") or "person", ""):
            kernel.wait()
            self._json(200, document.bring_in(given.get("project"), given.get("filename"), data, given.get("actor") or "person",
                                              mm=given.get("mm"), origin=given.get("from")))

    def _post(self, path: str, body: dict) -> None:
        """Answer one POST whose body has passed check_body. do_POST turns what this raises into a reply."""
        if path in ROUTES and path not in NO_KERNEL_POSTS:
            kernel.wait()
        if path == "/forma/document/op":
            self._json(200, document.open_document(body.get("project")).op(
                body.get("op"), body.get("body"), body.get("args"), actor=body.get("actor") or "person",
                label=body.get("label"), base_rev=body.get("baseRev"), preview=bool(body.get("preview"))))
        elif path == "/forma/document/read":
            from forma_cad import hands
            of, picked = document.open_document(body.get("project")), body.get("picked") or {}
            self._json(200, {"ok": True, "rev": of.rev, "bodies": {
                one["id"]: hands.describe(of, one["id"], body.get("whole") is not False, picked if picked.get("body") == one["id"] else None)
                for one in list(of.bodies) if body.get("bodies") is None or one["id"] in body["bodies"]}})
        elif path == "/forma/document/steps":
            from forma_cad import hands
            self._json(200, hands.work(document.open_document(body.get("project")), body.get("body"), body.get("steps"),
                                       actor=body.get("actor") or "agent", label=body.get("label"), base_rev=body.get("baseRev")))
        elif path == "/forma/check":
            from forma_cad import checks
            of = document.open_document(body.get("project"))
            with of.at_work(None, "check"):
                found = checks.run(of, body.get("kinds"), body.get("bodies"), clearance=body.get("clearance"), wall=body.get("wall"),
                                   printer=body.get("printer"), actor=body.get("actor") or "person")
            self._json(200, found)
        elif path == "/forma/document/adopt":
            self._json(200, document.adopt(body.get("project"), body.get("from"), body.get("names"),
                                           body.get("colors"), body.get("transforms")))
        elif path == "/forma/document/manage":
            self._json(200, document.manage(body.get("project"), body.get("do"), body.get("name")))
        elif path == "/forma/document/stop":
            self._json(200, {"ok": True, "stopped": document.open_document(body.get("project")).stop()})
        elif path == "/forma/document/picture":
            self._json(200, document.save_picture(body.get("project"), _decoded(body.get("png_b64"), "png_b64")))
        elif path == "/forma/document/export":
            self._json(200, document.send_out(body.get("project"), body.get("format"), body.get("bodies"), body.get("face"), apart=body.get("apart") is True, printer=body.get("printer")))
        elif path == "/forma/document/slicer":
            self._json(200, document.to_slicer(body.get("project"), body.get("bodies"), body.get("slicer")))
        elif path == "/forma/document/quote":
            self._json(200, document.for_quote(body.get("project"), body.get("bodies")))
        elif path == "/forma/document/folder":
            self._json(200, document.show_folder(body.get("project")))
        elif path == "/forma/document/import":
            self._json(200, document.bring_in(body.get("project"), body.get("filename"),
                                              _decoded(body.get("data_b64"), "data_b64"), body.get("actor") or "person",
                                              mm=body.get("mm"), origin=body.get("from")))
        elif path == "/forma/ai/generate":
            self._ai_generate(body)
        elif path == "/forma/ai/from_drawing":
            self._ai_from_drawing(body)
        elif path == "/forma/ai/edit":
            self._ai_edit(body)
        elif path == "/forma/ai/steps":
            self._ai_steps(body)
        elif path == "/forma/ai/trellis":
            self._ai_trellis(body)
        elif path == "/forma/provider/key":
            self._json(200, self._provider_set_key(body))
        elif path == "/forma/dfm":
            self._json(200, self._dfm(body))
        else:
            self._json(404, {"ok": False, "error": f"no route {path}"})

    # -- helpers --------------------------------------------------------------
    def _serve_static(self, path):
        root = SKETCHFORGE_DIST
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if not os.path.isdir(root):
            self._json(404, {"ok": False, "error": "the studio is not built (npm run export)"})
            return
        target = os.path.realpath(os.path.join(root, rel))
        if not target.startswith(os.path.realpath(root) + os.sep):
            self._json(403, {"ok": False, "error": "forbidden"})
            return
        if not os.path.isfile(target):
            target = os.path.join(root, "index.html")  # SPA fallback
        with open(target, "rb") as f:
            data = f.read()
        ctype = _CONTENT_TYPES.get(os.path.splitext(target)[1], "application/octet-stream")
        # Content-hashed bundles (Vite assets/, Next _next/static/) may cache
        # forever; index.html (and the SPA fallback) must never be cached or
        # the browser keeps running stale bundles after a rebuild.
        immutable = (rel.startswith("assets/") or rel.startswith("_next/static/")) and not target.endswith("index.html")
        cache = "public, max-age=31536000, immutable" if immutable else "no-store"
        self._binary(200, data, ctype, cache_control=cache)

    # -- parametric scene -------------------------------------------------
    # The keys the app is allowed to write. An allowlist, not a passthrough: this endpoint appends
    # to a file on the user's disk, and "whatever name the client sent" is not a thing to write into
    # a shell-sourced env file.
    _SETTABLE_KEYS = {
        "NVIDIA_API_KEY": "NVIDIA NIM — text-to-CAD and Chat",
        "FAL_KEY": "fal.ai — image-to-3D (TRELLIS)",
        "OLLAMA_HOST": "Ollama — a local model, no key needed",
        "GARY_AI_URL": "any other service that speaks OpenAI's way: its address",
        "GARY_AI_MODEL": "the model to ask there",
        "GARY_AI_KEY": "the key for it; a server on this computer may need none",
        "OLLAMA_BASE_URL": "the same as OLLAMA_HOST, under the name the app gave it until 2026-12-23",
    }

    def _provider_set_key(self, body):
        """Save a provider key to ~/.config/3d3d/forma.env (chmod 600) — WO-72.

        Public downloaders were handed AI features that could not possibly work: the keys came from
        Your own environment, and there was no way to enter your own. The key never leaves this
        machine; it goes in the same file `python -m nim config set` writes, and the only thing that
        comes back is whether the provider now answers.
        """
        from nim import config as nim_config
        from nim import providers

        name = str(body.get("name", ""))
        if name not in self._SETTABLE_KEYS:
            return {"ok": False, "error": f"unknown key {name!r}",
                    "settable": sorted(self._SETTABLE_KEYS)}
        value = str(body.get("value", "")).strip()
        if not value:
            return {"ok": False, "error": "the key is empty"}
        if name.startswith("OLLAMA_") or name == "GARY_AI_URL":
            if name == "GARY_AI_URL":
                value = providers.address(value)
            else:
                name = "OLLAMA_HOST"
            try:
                parts = urlparse(value if "//" in value else f"http://{value}")
                right = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0 and " " not in value
            except ValueError:
                right = False
            if not right:
                raise InputError(f"{value!r} is not an address", hint="It looks like http://localhost:11434." if name == "OLLAMA_HOST" else "It looks like https://openrouter.ai/api/v1.")
        try:
            nim_config.set_key(name, value)
            if os.environ.get(name):
                os.environ[name] = value        # it would win over what was just saved
        except OSError as e:
            return {"ok": False, "error": f"could not write ~/.config/3d3d/forma.env: {e}"}
        # providers.status() re-reads forma.env on every call (nim.config.get does no caching), so
        # what comes back is what the provider actually says now — not what we hope it says.
        return {"ok": True, "saved": name, "result": providers.status()}

    def _dfm(self, body):
        """Review a project/library STEP or mesh in mm without touching hardware."""
        from forma_cad.dfm import review
        requested = body.get("path")
        if not isinstance(requested, str) or not requested:
            return {"ok": False, "error": "path must name a file under projects/ or the parts library", "measured": None}
        path = os.path.realpath(os.path.join(DATA_ROOT, requested))
        roots = (os.path.realpath(PROJECTS_ROOT), os.path.realpath(LIBRARY_ROOT))
        if not any(path.startswith(root + os.sep) for root in roots):
            return {"ok": False, "error": "DFM path must stay under projects/ or the parts library", "measured": None}
        return review(path, body.get("process") or "fdm")

    @staticmethod
    def _write_step(project: str) -> None:
        """A document of several bodies writes its STEP file only when something wants to read it."""
        opened = document.open_document(project)
        if opened.version == 2:
            opened.step_file()

    def _printer_status(self):
        """Read-only Prusa Core ONE L status for the Print tab (WO-45). SAFE: queries
        PrusaLink, never sends the printer a job (that stays on the confirm-gated
        gary_printer_* MCP tools, a person's action). Fast-fails with a 1.5s TCP reachability
        pre-check so an offline printer returns 'offline' immediately instead of hanging
        the tab on PrusaLink's 30s HTTP timeout. Returns {ok, result} or {ok:False, error}."""
        import socket
        import sys
        from urllib.parse import urlparse
        host_url = os.environ.get("PRUSALINK_HOST", "http://192.168.1.100")
        parsed = urlparse(host_url if "://" in host_url else "http://" + host_url)
        hostname = parsed.hostname or "192.168.1.100"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.settimeout(1.5)
        try:
            probe.connect((hostname, port))
        except OSError:
            self._json(200, {"ok": False, "error": "printer offline / unreachable"})
            return
        finally:
            probe.close()
        printer_dir = os.path.join(GARY_ROOT, "overlay", "printer", "scripts")
        if printer_dir not in sys.path:
            sys.path.insert(0, printer_dir)
        try:
            from printer.prusalink import status as _status
            self._json(200, {"ok": True, "result": _status()})
        except Exception as e:  # noqa: BLE001 — printer offline/unreachable is a normal, shown state
            self._json(200, {"ok": False, "error": f"printer unreachable: {e}"})

    # -- a typed request ------------------------------------------------------
    # Each of these asks a model that may cost its owner money, so they run only when a person presses Send.
    def _ai_generate(self, body):
        """Words in, a part out: {description}."""
        from nim.generate import generate_from_description

        description = (body.get("description") or "").strip()
        if not description:
            raise InputError("describe the part you want to generate")
        self._ask_model(body, lambda how: generate_from_description(description, forma_root=GARY_ROOT, **how))

    def _ai_from_drawing(self, body):
        """A drawing in, an exact solid out (WO-73): {image, notes}. A photo, a scan, a page of a PDF, or a sheet
        GaryCAD itself drew; the model reads the sizes and builds the part."""
        from nim.generate import generate_from_drawing

        image = (body.get("image") or "").strip()
        if not image.startswith("data:image/"):
            raise InputError("send the drawing as a data:image/... URL")
        notes = (body.get("notes") or "").strip()
        self._ask_model(body, lambda how: generate_from_drawing(image, notes, **how))

    def _ai_edit(self, body):
        """A script and a wish in, the changed script out (WO-03): {code, instruction}."""
        from nim.edit import edit_from_instruction

        code, instruction = body.get("code") or "", (body.get("instruction") or "").strip()
        if not code.strip():
            raise InputError("no current part to edit — build one first")
        if not instruction:
            raise InputError("say how you want to change the part")
        self._ask_model(body, lambda how: edit_from_instruction(code, instruction, **how))

    def _ai_steps(self, body):
        """A part that is not a script and a wish in: {body, instruction, picked}. The model answers with steps, and they are made
        here, as one undo step. A change the person made to this part meanwhile wins."""
        from forma_cad import hands
        from nim.steps import steps_from_words

        wish, of = (body.get("instruction") or "").strip(), document.open_document(body.get("project"))
        if not wish:
            raise InputError("say how you want to change the part")
        was = copy.deepcopy(hands.body_of(of, body.get("body")))
        if was["locked"]:
            raise InputError(f"{was['name']} is locked, so it stays as it is", hint="Unlock it first.")
        about = f"{was['name']}. {hands.describe(of, was['id'], picked=body.get('picked'))}"

        def apply(steps):
            rev = of.rev
            if next((one for one in of.bodies if one["id"] == was["id"]), None) != was:
                raise document.Conflict(rev)
            return hands.work(of, was["id"], steps, label=f"Asked: {wish}"[:90], base_rev=rev)

        made = self._with_model(body, lambda how: steps_from_words(wish, about, apply, **how))
        if made is None:
            return
        if made["ok"]:
            self._json(200, {"ok": True, "changed": made["done"]["changed"], "attempts": made["attempts"]})
        elif "cannot" in made:
            self._json(200, {"ok": False, "kind": "not_made", "error": made["cannot"], "hint": "Say it another way, or change it with the tools."})
        else:
            self._json(200, {"ok": False, "kind": "not_made", "hint": "Say it with more sizes, or ask for less at once.",
                             "error": f"The model did not get this change to work in {made['attempts']} tries. The last mistake: {made['error'][:300]}"})

    def _ask_model(self, body, make):
        """Let a model write a part, build and measure it, and answer with its script and its STEP. The project
        is not changed: whoever asked adds the part. It says what it is at as `progress` of the project, and
        it ends when the one who asked hangs up."""
        from nim.measure import other_size

        # A folder of its own: two that ask at once used to write into the same file.
        with tempfile.TemporaryDirectory(prefix="garycad-ask-") as folder:
            made = self._with_model(body, lambda how: make({"project_dir": folder, "filename": "part.py", **how}))
            if made is None:
                return
            reply = {"ok": True, "gpuLog": self._gpu_log, "attempts": made.get("attempts")}
            if made["ok"]:
                with open(made["step_path"], encoding="utf-8") as f:
                    reply.update(step=f.read(), code=made["code"], measured=made["measured"])
                doubt = made["assertion"] == "none" and other_size(made["measured"], str(body.get("description") or ""))
                if doubt:
                    reply["doubt"] = doubt
            elif made.get("built"):               # it is a part, though its own sums do not fit it
                built = made["built"]
                reply.update(step=built["step"], code=built["code"], measured=built["measured"],
                             doubt=built["doubt"] or _other_than_meant(built["measured"], built["expected"]))
            else:
                last = str(made.get("last_output") or made.get("error")).replace(folder + os.sep, "").splitlines()[0]
                reply.update(ok=False, kind="not_made", code=made.get("code"), hint="Say it with more sizes, or ask for less at once.",
                             error=f"The model did not get this part to work in {made.get('attempts')} tries. The last mistake: {last[:300]}")
        self._json(200, reply)

    def _with_model(self, body, make):
        """What `make` made with the model that was asked for, or None when the caller has its answer already."""
        from nim.client import ProviderError

        self._gpu_log = None
        if body.get("provider") == "ollama":
            allowed, self._gpu_log = _ollama_gpu_gate(str(body.get("model") or ""))
            if not allowed:
                self._json(200, {"ok": False, "error": self._gpu_log, "gpuLog": self._gpu_log})
                return None
        try:
            with events.progress(str(body.get("job") or "model"), "the model is getting ready") as say, \
                 stop.Work(say) as work, self._until_hung_up(work):
                return make({"provider": body.get("provider") or None, "model_name": body.get("model") or None})
        except stop.Stopped:
            self.close_connection = True      # nobody is there to hear an answer
        except ProviderError as e:
            self._json(200, {"ok": False, "kind": "no_model", "error": e.plain, "hint": e.hint})
        except ValueError as e:               # a model that cannot see, or an unknown one
            self._json(200, {"ok": False, "kind": "no_model", "error": str(e)})
        return None

    @contextmanager
    def _until_hung_up(self, work: stop.Work):
        """Stops the work when the connection of this request closes: the person pressed Stop, or the window is gone."""
        over = threading.Event()

        def watch():
            while not over.wait(0.3):
                try:
                    gone = select.select([self.connection], [], [], 0)[0] and not self.connection.recv(1, socket.MSG_PEEK)
                except (OSError, ValueError):
                    gone = True
                if gone:
                    work.stop()
                    return
        threading.Thread(target=watch, daemon=True).start()
        try:
            yield
        finally:
            over.set()

    def _ai_trellis(self, body):
        """Generate tab (WO-46): text/image -> 3D via NVIDIA-hosted Microsoft
        Trellis, returned as STL bytes so the studio imports it through its own
        mesh path (identical to a library STL). Trellis is a generative MESH tool
        (not exact B-rep), so the result is a mesh body — distinct from the exact
        _ai_generate path. It makes a real external provider call, so it ONLY runs
        on the user's explicit Generate click; never auto-fired. Empty input ->
        400 before any call (no spend). For IMAGE mode, provider:"trellis2" +
        authorize_paid uses the HIGH-FIDELITY fal.ai TRELLIS.2 path (your FAL_KEY,
        ~$0.30/gen, metered) which conditions directly on the image; otherwise the
        free NVIDIA-hosted preview (VLM->text) is used. Text mode is NVIDIA-only."""
        mode = (body.get("mode") or "").strip().lower()
        prompt = (body.get("prompt") or "").strip()
        image_b64 = (body.get("image_b64") or "").strip()
        if not prompt and not image_b64:
            self._json(400, {"ok": False, "error": "describe the object or upload an image to generate"})
            return
        if not mode:
            mode = "image" if (image_b64 and not prompt) else "text"

        from nim import trellis as _trellis
        seed = int(body.get("seed") or 0)
        try:
            if mode == "image":
                image_type = body.get("image_type") or "image/png"
                ext = ".png" if "png" in image_type else ".jpg"
                try:
                    img_bytes = base64.b64decode(image_b64, validate=True)
                except Exception as e:  # noqa: BLE001
                    self._json(200, {"ok": False, "error": f"invalid base64 image: {e}"})
                    return
                if len(img_bytes) > MAX_IMPORT_BODY_BYTES:
                    self._json(200, {"ok": False, "error": "image too large"})
                    return
                with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
                    tf.write(img_bytes)
                    tmp_path = tf.name
                provider = (body.get("provider") or "").strip().lower()
                use_fal = provider == "trellis2"
                resolution = int(body.get("resolution") or 1024)
                if use_fal and not body.get("authorize_paid"):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    from nim import usage as _usage
                    cost = _usage.estimate_cost("trellis2", resolution)
                    self._json(200, {"ok": False, "kind": "needs_authorize", "costUsd": cost,
                                     "error": f"High-quality fal.ai TRELLIS.2 (~${cost:.2f}) needs your OK."})
                    return
                try:
                    if use_fal:
                        result = _trellis.generate_trellis2(tmp_path, resolution=resolution, seed=seed)
                    else:
                        result = _trellis.generate_from_image_file(tmp_path, seed=seed)
                finally:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                if use_fal:
                    from nim import usage as _usage
                    import hashlib as _hashlib
                    _usage.record_generation(DATA_ROOT, provider="trellis2", resolution=resolution,
                                             project="_ai-trellis", ok=True,
                                             image_sha256=_hashlib.sha256(img_bytes).hexdigest())
            else:
                result = _trellis.generate_text(prompt, seed=seed)
        except _trellis.TrellisError as e:
            self._json(200, {"ok": False, "error": f"trellis: {e}"})
            return
        except Exception as e:  # noqa: BLE001 — surface provider/config errors to the UI, don't 500
            self._json(200, {"ok": False, "error": f"generation failed: {e}"})
            return

        glb_bytes = result.glb_bytes
        if not glb_bytes or glb_bytes[:4] != b"glTF":
            self._json(200, {"ok": False, "error": "trellis returned no valid GLB"})
            return
        # GLB -> STL so the studio imports it through its existing mesh path.
        try:
            import io
            import trimesh
            mesh = trimesh.load(io.BytesIO(glb_bytes), file_type="glb", force="mesh")
            stl_bytes = mesh.export(file_type="stl")
        except Exception as e:  # noqa: BLE001
            self._json(200, {"ok": False, "error": f"could not convert generated mesh to STL: {e}"})
            return
        self._json(200, {"ok": True,
                         "stl_b64": base64.b64encode(stl_bytes).decode("ascii"),
                         "description": getattr(result, "description", None),
                         "measured": None, "measurement_reason": "generated GLB scale is unspecified; import into a scene with known mm scale before physical measurement",
                         "meshMeasurements": {**measure_mesh(mesh), "units": "source coordinates", "volume_units": "source coordinates cubed"}})

    def _library_index(self):
        """The parts library for the Add dialog. A part lies at domains/marine/parts/<category>/<file>, and `file` is <id>.step unless the row says otherwise."""
        parts = [{"id": p["id"], "name": p.get("name") or p["id"], "category": p.get("category"), "family": p.get("family"),
                  "file": p.get("file") or f"{p['id']}.step", **({"simplified": True} if p.get("simplified") else {})}
                 for p in library_parts() if p.get("id")]
        return {"ok": True, "total": len(parts), "categories": dict(Counter(p["category"] for p in parts)), "parts": parts}

    def _handle_download(self, q):
        proj_name = safe_project(q.get("project", [""])[0])
        sheet = safe_stem(q.get("name", [""])[0])
        fmt = (q.get("format", ["step"])[0] or "step").lower()
        if fmt not in ("step", "stl", "pdf", "dxf"):
            self._json(400, {"ok": False, "error": "unsupported format — use step, stl, pdf, or dxf"})
            return

        proj = Project(DATA_ROOT, proj_name).load()
        os.makedirs(proj.step_dir, exist_ok=True)

        if fmt == "pdf":
            folders = _blueprint_dirs(os.path.join(DATA_ROOT, "projects", proj_name))
            pdfs = [os.path.join(folder, f) for folder in folders for f in sorted(os.listdir(folder))
                    if f.endswith(".pdf") and (not sheet or f[:-4] == sheet)]
            if not pdfs:
                self._json(404, {"ok": False, "error": f"no PDF blueprint found for project {proj_name}"})
                return
            with open(pdfs[0], "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition",
                             f'attachment; filename="{os.path.basename(pdfs[0])}"')
            self._cors()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if fmt == "dxf":
            folders = _blueprint_dirs(os.path.join(DATA_ROOT, "projects", proj_name))
            dxfs = [os.path.join(folder, f) for folder in folders for f in sorted(os.listdir(folder))
                    if f.endswith(".dxf") and (not sheet or f[:-4] == sheet)]
            if not dxfs:
                self._json(404, {"ok": False, "error": f"no DXF blueprint found for project {proj_name}"})
                return
            with open(dxfs[0], "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/dxf")
            self.send_header("Content-Disposition",
                             f'attachment; filename="{os.path.basename(dxfs[0])}"')
            self._cors()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if not (fmt == "step" and sheet) and not proj.features and not os.path.exists(proj.step_path):
            self._json(404, {"ok": False, "error": "project is empty"})
            return

        if fmt == "step":
            # STEP: browser download (Content-Disposition attachment).
            #
            # `name` addresses ONE part inside the project. It was already parsed (and validated)
            # above for the PDF/DXF branches and then silently dropped here, so format=step could
            # only ever hand back projects/<p>/STEP/<p>.step — asking for the saddle or the arm
            # returned the whole assembly instead. That is what the Projects tab needs, and it is
            # why nothing but the assembly could be put on screen.
            if sheet:
                out = os.path.realpath(os.path.join(proj.step_dir, f"{sheet}.step"))
                # safe_stem() already bars separators and "..", but the join is still checked
                # against the resolved step dir — a symlink inside STEP/ would otherwise escape.
                if not out.startswith(os.path.realpath(proj.step_dir) + os.sep) \
                        or not os.path.isfile(out):
                    self._json(404, {"ok": False,
                                     "error": f"no part {sheet!r} in project {proj_name}"})
                    return
                fname = f"{sheet}.step"
            else:
                if not os.path.exists(proj.step_path) and proj.features:
                    shape = scene.evaluate(proj.features)
                    geometry.write_shape(shape, proj.step_path)
                out = proj.step_path
                fname = f"{proj_name}.step"
            with open(out, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/step")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self._cors()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            # STL: write directly to ~/Desktop/3D3D-STL/ and return JSON path
            from pathlib import Path
            stl_dir = Path.home() / "Desktop" / "3D3D-STL"
            # This path is a symlink to an external drive on this machine. A broken
            # symlink (target unmounted) makes even mkdir(exist_ok=True) raise
            # FileExistsError instead of succeeding or failing clearly — check for
            # that specific case first so the user gets a real message, not a 500.
            if stl_dir.is_symlink() and not stl_dir.exists():
                self._json(500, {"ok": False, "error": (
                    f"STL export folder '{stl_dir}' is a symlink to a drive that "
                    "isn't connected right now — plug it in and try again."
                )})
                return
            stl_dir.mkdir(parents=True, exist_ok=True)
            out = stl_dir / f"{proj_name}.stl"
            if not proj.features and not os.path.exists(proj.step_path):
                self._json(404, {"ok": False, "error": "nothing to export yet — add a shape first"})
                return
            shape = scene.evaluate(proj.features) if proj.features else geometry.load_shape(proj.step_path)
            exchange.write([{"name": proj_name, "shape": shape}], "stl", str(out))
            self._json(200, {"ok": True, "saved_to": str(out), "format": "stl", "measured": measure_shape(shape)})

    def _handle_blueprint(self, q):
        project = safe_project(q.get("project", [""])[0])
        if not project:
            self._json(400, {"ok": False, "error": "missing project parameter"})
            return

        proj_dir = os.path.join(DATA_ROOT, "projects", project)
        step_dir = os.path.join(proj_dir, "STEP")
        dxf_dir = os.path.join(proj_dir, "DXF")
        os.makedirs(step_dir, exist_ok=True)
        os.makedirs(dxf_dir, exist_ok=True)

        if q.get("bodies") or q.get("each"):
            self._json(200, self._sheets_of_bodies(project, dxf_dir, q))
            return

        # A project holds a set of sheets, not one drawing: an arm, a saddle, a section, an
        # assembly. `sheet` names the output stem, `stepFile` picks which solid to draft, and
        # `annotations` (projects/<p>/sheets/<name>.json) carries the callouts, tables and notes
        # the auto-dimensioner cannot infer. `sheetOnly` drafts from annotations with no solid at
        # all — that is how a blueprint gets reviewed before its geometry exists.
        stem = safe_stem(q.get("name", [""])[0]) or f"{project}_blueprint"
        sheet_only = (q.get("sheetOnly", [""])[0] or "").lower() in ("1", "true", "yes")
        ann_name = safe_stem(q.get("annotations", [""])[0])
        ann_path = ""
        if ann_name:
            ann_path = os.path.join(proj_dir, "sheets", f"{ann_name}.json")
            if not os.path.exists(ann_path):
                self._json(404, {"ok": False, "error": f"no annotation sheet '{ann_name}.json' in {project}/sheets/"})
                return
        if sheet_only and not ann_path:
            self._json(400, {"ok": False, "error": "sheetOnly needs an annotations sheet"})
            return

        step_path = ""
        if not sheet_only:
            want = safe_stem(q.get("stepFile", [""])[0]) or project
            step_path = os.path.join(step_dir, f"{want}.step")
            if not os.path.exists(step_path):
                if q.get("stepFile", [""])[0]:
                    self._json(404, {"ok": False, "error": f"no STEP part {want!r} in project {project!r}"})
                    return
                steps = [os.path.join(step_dir, f) for f in sorted(os.listdir(step_dir)) if f.endswith(".step")] if os.path.isdir(step_dir) else []
                if steps:
                    step_path = steps[0]
                else:
                    proj = Project(DATA_ROOT, project).load()
                    if proj.features:
                        shape = scene.evaluate(proj.features)
                        geometry.write_shape(shape, step_path)
                    else:
                        self._json(404, {"ok": False, "error": f"no STEP model found for project '{project}'"})
                        return

        # HLR (hidden-line) drafting chokes and can grind for the full 120s timeout
        # on a heavily-faceted STEP — an imported/generated mesh sewn into thousands
        # of tiny planar faces. Guard it: engineering drawings need a clean B-rep, so
        # tell the user plainly and instantly instead of hanging (WO-18).
        part = geometry.load_shape(step_path) if step_path else None
        _face_n = len(geometry.enumerate_faces(part)) if part else 0
        if _face_n > 1500:
            self._json(200, {"ok": False, "kind": "too_faceted",
                             "error": (f"This part is a high-detail mesh ({_face_n} faces) — engineering "
                                       "drawings need a simpler solid. Simplify it first (lower the import "
                                       "triangle budget), then make the drawing.")})
            return

        dxf_path = os.path.join(dxf_dir, f"{stem}.dxf")

        views = q.get("views", ["front,top,right,iso"])[0]
        sheet = q.get("sheet", ["A3"])[0]
        material = q.get("material", ["PETG / Tough PLA"])[0]
        section = q.get("section", [""])[0]
        tolerance = q.get("tolerance", [""])[0]
        title = q.get("title", [""])[0]
        dwg = q.get("dwg", [""])[0]
        no_auto = (q.get("noAutoDims", [""])[0] or "").lower() in ("1", "true", "yes")
        no_holes = (q.get("noHoleDims", [""])[0] or "").lower() in ("1", "true", "yes")

        cmd = [step_path] if step_path else []
        # Name and value in one word: a title may begin with a dash.
        cmd += [f"--{name}={value}" for name, value in (
            ("views", views), ("sheet", sheet), ("material", material), ("annotations", ann_path),
            ("tolerance", tolerance), ("title", title), ("dwg-number", dwg), ("section", section)) if value]
        cmd += [f"--{name}" for name, wanted in (
            ("pdf", True), ("sheet-only", sheet_only), ("no-auto-dims", no_auto), ("no-hole-dims", no_holes)) if wanted]
        sheets.draw(dxf_path, cmd)
        self._json(200, {
            "ok": True,
            "project": project,
            "sheet": stem,
            "measured": measure_shape(part) if part else None,
            "measurement_reason": "annotation-only sheet has no geometry" if not step_path else None,
            "title": title or f"{project.upper().replace('-', ' ')} - ENGINEERING BLUEPRINT",
            "dxfUrl": f"/forma/download?project={project}&format=dxf&name={stem}",
            "pdfUrl": f"/forma/download?project={project}&format=pdf&name={stem}",
            "previewUrl": f"/forma/blueprint/preview?project={project}&name={stem}",
        })

    @staticmethod
    def _sheets_of_bodies(project: str, folder: str, q) -> dict:
        def given(name: str, usual: str = "") -> str:
            return q.get(name, [usual])[0]
        stem = safe_stem(given("name")) or f"{project}_blueprint"
        more = [f"--{name}={given(name, usual)}" for name, usual in (
            ("views", "front,top,right,iso"), ("sheet", "A3"), ("material", "PETG / Tough PLA"), ("tolerance", "")) if given(name, usual)]
        with events.request(project):
            made = sheets.of_document(
                document.open_document(project), folder, stem, chosen=given("bodies", "shown"), each=given("each").lower() in ("1", "true", "yes"),
                section=given("section"), title=given("title"), revision=given("revision"), by=given("by"), more=more)
        named = f"project={quote(project)}&name={quote(stem)}"
        return {"ok": True, "project": project, "sheet": stem, "title": made["sheets"][0]["title"], **made,
                "dxfUrl": f"/forma/download?{named}&format=dxf", "pdfUrl": f"/forma/download?{named}&format=pdf",
                "previewUrl": f"/forma/blueprint/preview?{named}"}

    def _handle_blueprint_preview(self, q):
        project = safe_project(q.get("project", [""])[0])
        sheet = safe_stem(q.get("name", [""])[0])
        pdfs = [os.path.join(folder, name) for folder in _blueprint_dirs(os.path.join(DATA_ROOT, "projects", project))
                for name in sorted(os.listdir(folder)) if name.endswith(".pdf") and sheet in ("", name[:-4])]
        try:
            picture = sheets.picture(pdfs[0])
        except (IndexError, FileNotFoundError):         # none, or its project was deleted just now
            self._json(404, {"ok": False, "error": "that sheet has not been drawn"})
            return
        self._binary(200, picture, "image/png")

def main():
    if sys.platform == "linux":
        import ctypes
        # Every request is a thread of its own, and each would get a store of memory of its own that is never given back.
        ctypes.CDLL(None).mallopt(-8, 2)            # M_ARENA_MAX
    # First boot of a packaged install: the user-data dir doesn't exist yet.
    os.makedirs(PROJECTS_ROOT, exist_ok=True)
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    kernel.start(after=Handler.answered)
    sys.stderr.write(f"[garycad] listening on http://{HOST}:{PORT} (data: {DATA_ROOT})\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
