"""`@stage` — a content-addressed cache of the build DAG (WO-125).

The R5 night cost 25 build cycles at 10 to 35 minutes each, and `rock_bodies()` — two to three
minutes of a 284 s mountain build — was recomputed byte-identically every single time because a
drawer got 2 mm wider somewhere downstream. This decorator caches a function's return value on
disk, keyed on its **inputs**: the operation, its parameters, its own source, the source of the
helpers it calls, the module constants it reads, and the keys of the staged values handed to it.

**Never on output geometry.** Kernels are not byte-deterministic; two runs of the same boolean
can differ in the last bits. Keying on inputs is the only key that is both sound and cheap.

    from forma_cad.stage import stage

    @stage
    def rock_bodies(seed: int, amp: float):
        ...

    @stage(name="drawers", extra=[DRAWER_SPEC])   # extra: values the walker cannot see
    def drawer_fronts(width):
        ...

Control:
    GARY_STAGE_CACHE=0        disable (every call runs, nothing is written)
    GARY_STAGE_CACHE=<dir>    where to keep it (default ~/.cache/forma/stage)
    GARY_STAGE_CACHE_MB=5000  evict oldest by mtime past this
    python -m forma_cad.stage stats | clear
    stage.bust(fn)             drop one function's entries
    stage.report()             "stage: 7 hits, 2 misses, 412.3 s saved"; also printed at exit

**It cannot tell a side effect from a result.** A function that writes a file and returns None
will be "run" from cache the second time and the file will not appear. Decorate the stages, not
the `export_all()` that writes them out. No pickle, ever: a pickled OCP object is not stable
across versions and a cache that deserialises arbitrary code is a hole.

**Untracked means miss, never guess (WO-134).** The key walker follows every function it can
read the source of that is not in site-packages or the stdlib — the same module, another
directory, a helper of a helper 20 deep. Where it cannot see (no source, or the depth bound of
32 exhausted) the key gets a nonce, so that call is a miss every time and a warning names the
function. The verification of 2026-09-06 found the previous walker stopping at depth 8 and at
the directory boundary and contributing the helper's NAME there, which let an edit to that
helper serve the old geometry. A user-code class contributes its source and its attributes, so
`Settings.scale = 2` is a miss too. Site-packages stays name-only under the kernel versions.
The identity map for Manifolds holds 32 objects; the 33rd falls back to a geometry digest,
which is a miss on the next hit, never a wrong one.
"""
from __future__ import annotations

import atexit
import functools
import hashlib
import inspect
import json
import os
import sys
import sysconfig
import textwrap
import time
import types
import typing
import warnings
import weakref

STAGE_FORMAT = 3
_DEFAULT_DIR = os.path.join(os.path.expanduser("~"), ".cache", "forma", "stage")
_MAX_DEPTH = 32
_DEFAULT_CAP_MB = 5000
_WARNED: set = set()

_HITS = 0
_MISSES = 0
_SAVED_S = 0.0

# A staged value carries its key, so a downstream stage keys on its parents rather than on the
# geometry itself. manifold3d.Manifold cannot be weakly referenced (nanobind), so a Manifold is
# always digested from its mesh arrays instead — exact, and cheap next to the boolean that made
# it. build123d Shape and trimesh.Trimesh are weak-keyable and use this map.
_KEY_OF: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_DIGEST_OF: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

# The same map for values that cannot be weak keys (manifold3d.Manifold). A geometry digest is
# NOT enough for these: a Manifold rebuilt from the cache is the same solid but not the same
# triangle soup, so the digest changes on a hit and every downstream stage misses. That is
# measured, not theoretical — it cost every drawer stage a miss on 2026-09-06. The identity of
# the object is what carries the DAG, so the map holds the object itself.
# ponytail: FIFO of 32, which is more stages than any build here has. If a build ever needs
# more, make it an LRU keyed on the stage label.
_ID_KEYS: dict = {}
_ID_KEYS_MAX = 32


class StageError(Exception):
    """Base for the two things @stage refuses to guess about."""


class StageKeyError(StageError):
    """An argument whose type cannot be turned into a key. Keying it wrong would serve the
    wrong geometry, which is worse than not caching at all."""


class StageTypeError(StageError):
    """A return type that cannot be written to disk without pickle."""


# --------------------------------------------------------------------------- switches


def enabled() -> bool:
    value = os.environ.get("GARY_STAGE_CACHE")
    if value is None:
        return True
    return value.strip().lower() not in ("0", "", "off", "false", "no")


def cache_dir() -> str:
    value = (os.environ.get("GARY_STAGE_CACHE") or "").strip()
    if value and value.lower() not in ("0", "1", "on", "off", "true", "false", "yes", "no"):
        return os.path.expanduser(value)
    return _DEFAULT_DIR


def cap_bytes() -> int:
    try:
        return int(float(os.environ.get("GARY_STAGE_CACHE_MB", _DEFAULT_CAP_MB)) * 1024 * 1024)
    except ValueError:
        return _DEFAULT_CAP_MB * 1024 * 1024


def _numpy():
    return sys.modules.get("numpy") or __import__("numpy")


@functools.lru_cache(maxsize=1)
def _kernel_versions() -> str:
    """Kernel versions ride in the key: a BRep written by one OCCT is not promised to another."""
    from importlib.metadata import PackageNotFoundError, version

    out = []
    for pkg in ("build123d", "manifold3d", "trimesh", "numpy"):
        try:
            out.append(f"{pkg}={version(pkg)}")
        except PackageNotFoundError:
            out.append(f"{pkg}=absent")
    return ";".join(out)


# --------------------------------------------------------------------------- the key


def _untracked(what: str, why: str) -> str:
    """The key contribution of something the walker cannot read: a nonce, so the key can never
    repeat and the call is a miss, plus one warning naming it. Guessing a stable string here is
    how a stale solid gets served."""
    if what not in _WARNED:
        _WARNED.add(what)
        warnings.warn(f"@stage cannot track {what} ({why}); every call that reaches it is a "
                      f"cache miss. Pass what it reads as an argument or in extra=[...].",
                      stacklevel=2)
    return f"<untracked {what}:{os.urandom(8).hex()}>"


def _norm_source(fn) -> str:
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return _untracked(getattr(fn, "__qualname__", repr(fn)), "no source")
    lines = [line.rstrip() for line in textwrap.dedent(src).splitlines()]
    return "\n".join(line for line in lines if line.strip())


@functools.lru_cache(maxsize=1)
def _library_roots() -> tuple[str, ...]:
    roots = {sys.prefix, sys.base_prefix, sysconfig.get_paths().get("stdlib", ""),
             os.path.dirname(os.__file__)}
    return tuple(os.path.realpath(r) for r in roots if r)


def _is_user_code(value) -> bool:
    """Walk into anything whose source lives outside the interpreter's own trees: the tray's
    `src/`, this repo, `work/`, a temp dir — wherever your code is. site-packages and the
    stdlib contribute a name, and the kernel versions in the key cover them."""
    try:
        path = os.path.realpath(inspect.getfile(value))
    except (TypeError, OSError):
        return False
    return not any(path == r or path.startswith(r + os.sep) for r in _library_roots())


def _code_names(code, seen=None) -> set:
    """Global names this code touches, including inside comprehensions and nested defs."""
    seen = seen if seen is not None else set()
    if id(code) in seen:
        return set()
    seen.add(id(code))
    names = set(code.co_names)
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            names |= _code_names(const, seen)
    return names


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _const_key(value, depth: int = _MAX_DEPTH) -> str:
    """A referenced module-level value, for the key. Never raises: a module may hold anything.
    An instance of a user-code class contributes its attributes (`DRAWER_SPEC = Spec(w=96)`
    changing to 92 is a miss); anything else unrecognised contributes its type name so at
    least a swap is visible."""
    try:
        return _arg_key(value, depth)
    except StageKeyError:
        cls = type(value)
        if _is_user_code(cls) and hasattr(value, "__dict__"):
            try:
                return (f"{cls.__module__}.{cls.__qualname__}"
                        + _arg_key(dict(vars(value)), depth - 1))
            except StageKeyError:
                pass
        return f"{cls.__module__}.{cls.__qualname__}"


def _class_fingerprint(cls, depth: int, seen: set) -> str:
    """A user-code class: its source and its plain attributes. The source covers the methods;
    the attributes catch `Settings.scale = 2` set at run time, which the source cannot see.
    ponytail: the methods' own globals are not walked (a method reading a module constant
    through the class is keyed by the class source only); make methods go through
    _fn_fingerprint if a build ever keys a stage on one."""
    ident = f"{cls.__module__}.{cls.__qualname__}"
    if ident in seen:
        return ident
    seen.add(ident)
    parts = [ident, _norm_source(cls)]
    for name, value in sorted(vars(cls).items()):
        if name.startswith("__") or callable(value) or isinstance(
                value, (staticmethod, classmethod, property)):
            continue
        parts.append(f"{name}={_const_key(value, depth - 1)}")
    return "\n".join(parts)


def _fn_fingerprint(fn, depth: int = _MAX_DEPTH, seen: set | None = None) -> str:
    """The function's source, the source of every user-code helper it calls (recursively), and
    the values of the module constants it reads. This is the item that catches
    ROCK_TERRACE = 7 -> 8, and an edit to a helper of a helper in another directory."""
    # A staged function reached through another stage must contribute ITS OWN source, not the
    # decorator's. `functools.wraps` copies `__module__`, so the wrapper looks like a sibling
    # and the walk drops into this module's internals — which means every edit to stage.py
    # invalidates every nested stage. Measured on 2026-09-06: one line changed here and a
    # 404 s cut_rock entry was thrown away.
    fn = getattr(fn, "stage_uncached", fn)
    seen = seen if seen is not None else set()
    ident = f"{getattr(fn, '__module__', '?')}.{getattr(fn, '__qualname__', repr(fn))}"
    if ident in seen:
        return ident
    if depth <= 0:
        return _untracked(ident, f"helper chain deeper than {_MAX_DEPTH}")
    seen.add(ident)

    parts = [ident, _norm_source(fn)]
    code = getattr(fn, "__code__", None)
    names = _code_names(code) if code else set()
    fn_globals = getattr(fn, "__globals__", None) or {}
    for name in sorted(names):
        if name in fn_globals:
            parts.append(f"{name}={_ref_key(fn_globals[name], names, depth - 1, seen)}")

    closure = getattr(fn, "__closure__", None) or ()
    for cell_name, cell in zip(code.co_freevars if code else (), closure):
        try:
            parts.append(f"free {cell_name}={_ref_key(cell.cell_contents, names, depth - 1, seen)}")
        except ValueError:  # an empty cell in a recursive closure
            parts.append(f"free {cell_name}=<empty>")
    return "\n".join(parts)


def _ref_key(value, names: set, depth: int, seen: set) -> str:
    """What one referenced object (a global, a closure cell, a module attribute) contributes.
    User code is walked; library code is named; anything else is a constant."""
    if (inspect.isfunction(value) or inspect.ismethod(value)) and _is_user_code(value):
        return ">" + _fn_fingerprint(value, depth, seen)
    if inspect.ismodule(value):
        if _is_user_code(value):
            return "module:" + _module_fingerprint(value, names, depth, seen)
        return f"module:{value.__name__}"
    if inspect.isclass(value):
        if _is_user_code(value):
            return "class:" + _class_fingerprint(value, depth, seen)
        return f"class:{value.__module__}.{value.__qualname__}"
    if inspect.isfunction(value) or inspect.isbuiltin(value) or inspect.ismethod(value):
        return f"fn:{getattr(value, '__module__', '?')}.{getattr(value, '__qualname__', '?')}"
    return _const_key(value, depth)


def _module_fingerprint(mod, names: set, depth: int, seen: set) -> str:
    """A user-code module reached as an object (`import u_tray_r4 as R4; R4.rock_bodies()`, or
    a module held in a closure): the attributes the calling code names, each keyed as a
    reference. Over-approximate on purpose — `co_names` carries every attribute name the
    code touches, so a name that happens to match an unrelated module attribute adds to the
    key and never subtracts from it."""
    ident = f"module {mod.__name__}"
    if depth <= 0:
        return _untracked(ident, f"reached deeper than {_MAX_DEPTH}")
    parts = [ident]
    attrs = vars(mod)
    for name in sorted(names):
        if name.startswith("__") or name not in attrs:
            continue
        parts.append(f"{name}={_ref_key(attrs[name], names, depth - 1, seen)}")
    return "\n".join(parts)


def _geometry_key(value) -> str | None:
    """A staged value's own key, else an exact digest of its geometry. None if not geometry."""
    try:
        known = _KEY_OF.get(value)
        if known:
            return f"stage:{known}"
    except TypeError:  # not hashable / not weak-referenceable
        pass
    held = _ID_KEYS.get(id(value))
    if held is not None and held[0] is value:
        return f"stage:{held[1]}"

    kind = _kind(value)
    if kind not in ("brep", "manifold", "trimesh"):
        return None
    try:
        cached = _DIGEST_OF.get(value)
        if cached:
            return cached
    except TypeError:
        cached = None

    np = _numpy()
    if kind == "manifold":
        mesh = value.to_mesh()
        digest = "manifold:" + _sha(
            f"{mesh.vert_properties.shape}{mesh.tri_verts.shape}"
        ) + hashlib.sha256(
            np.ascontiguousarray(mesh.vert_properties).tobytes()
            + np.ascontiguousarray(mesh.tri_verts).tobytes()
        ).hexdigest()
    elif kind == "trimesh":
        digest = "trimesh:" + hashlib.sha256(
            np.ascontiguousarray(value.vertices).tobytes()
            + np.ascontiguousarray(value.faces).tobytes()
        ).hexdigest()
    else:
        import io

        from build123d import export_brep

        buf = io.BytesIO()
        export_brep(value, buf)
        digest = "brep:" + hashlib.sha256(buf.getvalue()).hexdigest()

    try:
        _DIGEST_OF[value] = digest
    except TypeError:
        pass
    return digest


def _arg_key(value, depth: int = _MAX_DEPTH) -> str:
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return repr(value)
    np = sys.modules.get("numpy")
    if np is not None and isinstance(value, np.ndarray):
        return (f"ndarray:{value.dtype.str}:{value.shape}:"
                + hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest())
    if isinstance(value, tuple):
        return "(" + ",".join(_arg_key(v, depth) for v in value) + ")"
    if isinstance(value, list):
        return "[" + ",".join(_arg_key(v, depth) for v in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: repr(kv[0]))
        return "{" + ",".join(f"{_arg_key(k, depth)}:{_arg_key(v, depth)}" for k, v in items) + "}"
    if isinstance(value, (set, frozenset)):
        return "set(" + ",".join(sorted(_arg_key(v, depth) for v in value)) + ")"
    if inspect.isfunction(value) or inspect.ismethod(value):
        return "fn:" + _sha(_fn_fingerprint(value, depth))
    geo = _geometry_key(value)
    if geo is not None:
        return geo
    raise StageKeyError(
        f"@stage cannot key an argument of type "
        f"{type(value).__module__}.{type(value).__qualname__}. Pass it as numbers, strings, "
        f"tuples, dicts, a numpy array, a staged shape/mesh, or put a stable stand-in in the "
        f"decorator's extra=[...]."
    )


def _bound_args(fn, args, kwargs) -> str:
    """One canonical spelling of the call, so f(3) and f(a=3) are the same entry and a default
    that changes is a miss rather than a silent collision."""
    try:
        bound = inspect.signature(fn).bind(*args, **kwargs)
        bound.apply_defaults()
        return ",".join(f"{name}={_arg_key(value)}" for name, value in bound.arguments.items())
    except TypeError:  # a signature we cannot bind: key the raw call instead
        return ("args=" + ",".join(_arg_key(a) for a in args) + "|kwargs="
                + ",".join(f"{k}={_arg_key(v)}" for k, v in sorted(kwargs.items())))


def compute_key(fn, label: str, extra, args, kwargs) -> str:
    parts = [
        f"STAGE_FORMAT={STAGE_FORMAT}",
        _kernel_versions(),
        f"label={label}",
        _fn_fingerprint(fn),
        "call=" + _bound_args(fn, args, kwargs),
    ]
    if extra:
        parts.append("extra=" + ",".join(_const_key(e) for e in extra))
    return _sha("\n".join(parts))


# --------------------------------------------------------------------------- serialisation


def _kind(value) -> str | None:
    """Which writer owns this value. None means 'refuse'."""
    if _json_leaf(value):
        return "json"
    module = type(value).__module__ or ""
    if module.startswith("manifold3d") and type(value).__name__ == "Manifold":
        return "manifold"
    if module.startswith("trimesh") and type(value).__name__ == "Trimesh":
        return "trimesh"
    if module.startswith("build123d") and hasattr(value, "wrapped"):
        return "brep"
    if isinstance(value, tuple):
        return "tuple"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return None


def _json_leaf(value, depth: int = 12) -> bool:
    """Exactly recoverable through JSON — so no tuples, and no non-string dict keys."""
    if depth <= 0:
        return False
    if value is None or isinstance(value, (bool, int, float, str)):
        return True
    if isinstance(value, list):
        return all(_json_leaf(v, depth - 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_leaf(v, depth - 1) for k, v in value.items())
    return False


def _write_value(value, base: str, slot: str = "") -> dict:
    """Write one value beside `base`; return the descriptor that reads it back."""
    kind = _kind(value)
    if kind is None:
        raise StageTypeError(
            f"@stage cannot store a return value of type "
            f"{type(value).__module__}.{type(value).__qualname__}. Supported: build123d Shape, "
            f"manifold3d.Manifold, trimesh.Trimesh, JSON scalars, and tuples/lists/dicts of those."
        )
    if kind == "json":
        return {"t": "json", "v": value}
    if kind in ("tuple", "list"):
        return {"t": kind, "m": [_write_value(v, base, f"{slot}.{i}")
                                 for i, v in enumerate(value)]}
    if kind == "dict":
        keys = list(value.keys())
        if not all(_json_leaf(k) for k in keys):
            raise StageTypeError("@stage can only store dicts with JSON-able keys.")
        return {"t": "dict", "k": keys,
                "m": [_write_value(value[k], base, f"{slot}.{i}") for i, k in enumerate(keys)]}

    np = _numpy()
    if kind == "manifold":
        path = f"{base}{slot}.npz"
        mesh = value.to_mesh()
        np.savez(path, vert_properties=np.ascontiguousarray(mesh.vert_properties, np.float32),
                 tri_verts=np.ascontiguousarray(mesh.tri_verts, np.uint32))
        return {"t": "manifold", "f": os.path.basename(path)}
    if kind == "trimesh":
        path = f"{base}{slot}.npz"
        np.savez(path, vertices=np.ascontiguousarray(value.vertices, np.float64),
                 faces=np.ascontiguousarray(value.faces, np.int64))
        return {"t": "trimesh", "f": os.path.basename(path)}

    from build123d import export_brep

    path = f"{base}{slot}.brep"
    export_brep(value, path)
    return {"t": "brep", "f": os.path.basename(path)}


def _read_value(desc: dict, directory: str):
    t = desc["t"]
    if t == "json":
        return desc["v"]
    if t == "tuple":
        return tuple(_read_value(d, directory) for d in desc["m"])
    if t == "list":
        return [_read_value(d, directory) for d in desc["m"]]
    if t == "dict":
        return {k: _read_value(d, directory) for k, d in zip(desc["k"], desc["m"])}

    path = os.path.join(directory, desc["f"])
    if t == "brep":
        from build123d import import_brep

        return import_brep(path)

    np = _numpy()
    with np.load(path) as data:
        if t == "manifold":
            import manifold3d

            # nanobind refuses a borrowed view here; .copy() gives it an array it can own.
            verts = np.asarray(data["vert_properties"], dtype=np.float32).copy(order="C")
            tris = np.asarray(data["tri_verts"], dtype=np.uint32).copy(order="C")
            return manifold3d.Manifold(manifold3d.Mesh(verts, tris))
        if t == "trimesh":
            import trimesh

            return trimesh.Trimesh(vertices=data["vertices"], faces=data["faces"], process=False)
    raise StageTypeError(f"unknown cache descriptor {t!r}")


_SUPPORTED_ANNOTATIONS = (bool, int, float, str, type(None), list, dict, tuple)


def _annotation_supported(ann) -> bool:
    """A return annotation we can positively reject at decoration time. Unresolvable ones
    (strings under `from __future__ import annotations`, typing unions) are let through and
    checked on the first miss instead."""
    if ann is None or isinstance(ann, str):
        return True
    origin = typing.get_origin(ann)
    if origin is not None:
        ann = origin
    if not isinstance(ann, type):
        return True
    if ann in _SUPPORTED_ANNOTATIONS:
        return True
    module = getattr(ann, "__module__", "") or ""
    return module.split(".")[0] in ("build123d", "manifold3d", "trimesh")


# --------------------------------------------------------------------------- the store


def _sidecar(key: str) -> str:
    return os.path.join(cache_dir(), key + ".json")


def _entry_files(key: str) -> list[str]:
    directory = cache_dir()
    if not os.path.isdir(directory):
        return []
    return [os.path.join(directory, n) for n in os.listdir(directory)
            if n == key + ".json" or n.startswith(key + ".")]


def _drop(key: str) -> None:
    for path in _entry_files(key):
        try:
            os.remove(path)
        except OSError:
            pass


def _remember(value, key: str) -> None:
    try:
        _KEY_OF[value] = key
        return
    except TypeError:
        pass
    _ID_KEYS[id(value)] = (value, key)
    while len(_ID_KEYS) > _ID_KEYS_MAX:
        _ID_KEYS.pop(next(iter(_ID_KEYS)))
    if isinstance(value, (tuple, list)):
        # A stage that returns (mesh, state) still has to name the mesh, or the next stage
        # keyed on it misses. The suffix is the POSITION, not id(): an id is per-process, so
        # the member of a cached tuple would get a different name every run and every
        # downstream stage would miss. That is measured — it cost the drawer stages their
        # hits on 2026-09-06.
        for i, member in enumerate(value):
            _remember(member, f"{key}#{i}")


def _evict() -> None:
    directory = cache_dir()
    cap = cap_bytes()
    entries = []
    total = 0
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        path = os.path.join(directory, name)
        try:
            total += os.path.getsize(path)
        except OSError:
            continue
        if name.endswith(".json") and "." not in name[:-5]:
            entries.append((os.path.getmtime(path), name[:-5]))
    if total <= cap:
        return
    for _, key in sorted(entries):
        size = sum(os.path.getsize(p) for p in _entry_files(key) if os.path.exists(p))
        _drop(key)
        total -= size
        if total <= cap:
            return


# --------------------------------------------------------------------------- the decorator


def stage(fn=None, *, name: str | None = None, extra=None):
    """Cache this function's return value on disk, keyed on everything that feeds it."""
    if fn is None:
        return lambda f: _wrap(f, name, extra)
    return _wrap(fn, name, extra)


def _wrap(fn, name, extra):
    label = name or f"{fn.__module__}.{fn.__qualname__}"
    ann = getattr(fn, "__annotations__", {}).get("return")
    if isinstance(ann, str):
        # `from __future__ import annotations` hands us the text; resolve it the way typing
        # does, or leave it to the write-time check if it will not resolve.
        try:
            ann = typing.get_type_hints(fn).get("return", ann)
        except Exception:  # noqa: BLE001 — a forward ref we cannot see is not a reason to fail
            pass
    if not _annotation_supported(ann):
        raise StageTypeError(
            f"@stage cannot cache {label}: its declared return type {ann!r} is not serialisable. "
            f"Supported: build123d Shape, manifold3d.Manifold, trimesh.Trimesh, JSON scalars, "
            f"and tuples/lists/dicts of those."
        )

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        global _HITS, _MISSES, _SAVED_S
        if not enabled():
            return fn(*args, **kwargs)

        key = compute_key(fn, label, extra, args, kwargs)
        directory = cache_dir()
        side_path = _sidecar(key)
        if os.path.isfile(side_path):
            try:
                with open(side_path) as fh:
                    side = json.load(fh)
                value = _read_value(side["value"], directory)
            except Exception:  # noqa: BLE001 — a corrupt or stale entry is a miss, never a crash
                _drop(key)
            else:
                now = time.time()
                for path in _entry_files(key):
                    try:
                        os.utime(path, (now, now))
                    except OSError:
                        pass
                _HITS += 1
                _SAVED_S += float(side.get("elapsed_s") or 0.0)
                _remember(value, key)
                return value

        started = time.time()
        value = fn(*args, **kwargs)
        elapsed = time.time() - started
        _MISSES += 1

        os.makedirs(directory, exist_ok=True)
        base = os.path.join(directory, key)
        try:
            desc = _write_value(value, base)
        except StageTypeError:
            _drop(key)
            raise
        payload = sum(os.path.getsize(p) for p in _entry_files(key) if os.path.exists(p))
        tmp = side_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump({"function": label, "key": key,
                       "args_digest": _sha(_bound_args(fn, args, kwargs)),
                       "elapsed_s": round(elapsed, 3), "ts": int(started),
                       "bytes": payload, "value": desc}, fh)
        os.replace(tmp, side_path)
        _evict()
        _remember(value, key)
        return value

    wrapper.stage_label = label
    wrapper.stage_uncached = fn
    return wrapper


def bust(fn) -> int:
    """Drop every entry written by one stage. Returns how many were removed."""
    label = getattr(fn, "stage_label", None) or (
        fn if isinstance(fn, str) else f"{fn.__module__}.{fn.__qualname__}")
    directory = cache_dir()
    removed = 0
    for name in list(os.listdir(directory)) if os.path.isdir(directory) else []:
        if not (name.endswith(".json") and "." not in name[:-5]):
            continue
        try:
            with open(os.path.join(directory, name)) as fh:
                if json.load(fh).get("function") != label:
                    continue
        except Exception:  # noqa: BLE001
            continue
        _drop(name[:-5])
        removed += 1
    return removed


def report() -> str:
    line = f"stage: {_HITS} hits, {_MISSES} misses, {_SAVED_S:.1f} s saved"
    print(line, file=sys.stderr)
    return line


def counters() -> dict:
    return {"hits": _HITS, "misses": _MISSES, "savedSeconds": round(_SAVED_S, 3)}


def stats() -> dict:
    directory = cache_dir()
    entries, total = 0, 0
    functions: dict[str, int] = {}
    for name in list(os.listdir(directory)) if os.path.isdir(directory) else []:
        path = os.path.join(directory, name)
        try:
            total += os.path.getsize(path)
        except OSError:
            continue
        if name.endswith(".json") and "." not in name[:-5]:
            entries += 1
            try:
                with open(path) as fh:
                    fn = json.load(fh).get("function", "?")
                functions[fn] = functions.get(fn, 0) + 1
            except Exception:  # noqa: BLE001
                pass
    return {"enabled": enabled(), "path": directory, "entries": entries, "bytes": total,
            "mb": round(total / 1024 / 1024, 2), "capMb": round(cap_bytes() / 1024 / 1024),
            "byFunction": functions, **counters()}


def clear() -> int:
    directory = cache_dir()
    removed = 0
    for name in list(os.listdir(directory)) if os.path.isdir(directory) else []:
        try:
            os.remove(os.path.join(directory, name))
            removed += 1
        except OSError:
            pass
    return removed


@atexit.register
def _report_at_exit() -> None:
    if _HITS or _MISSES:
        report()


# The docstring's `stage.bust(fn)` / `stage.report()` must work whether `stage` is this module
# or the decorator imported from it.
stage.bust = bust
stage.report = report
stage.counters = counters
stage.stats = stats
stage.clear = clear


def _main(argv: list[str]) -> int:
    if not argv or argv[0] == "stats":
        print(json.dumps(stats(), indent=2))
        return 0
    if argv[0] == "clear":
        print(f"removed {clear()} files from {cache_dir()}")
        return 0
    print(f"unknown command {argv[0]!r} (use: stats | clear)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
