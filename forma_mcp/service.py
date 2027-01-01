"""Talks to a running GaryCAD service for the CAD process, which has no network of its own.

Two changes, and a look whether it runs and shows its pages: nothing else can be asked, and only of this one service."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from urllib.parse import quote

URL = os.environ.get("GARY_SERVICE_URL") or f"http://127.0.0.1:{os.environ.get('GARY_CAD_PORT') or 4193}"
PATHS = ("/forma/document/op", "/forma/document/import")
BUILD_TIMEOUT_S = 180


def answer(asked: dict) -> dict | None:
    """{"status", "reply"} from the service, or None when none runs on the same projects folder."""
    if asked["path"] == "/forma/health":
        return {"status": 200, "reply": {"ok": True}} if _projects() is not None else None
    if asked["path"] == "/":
        url = f"{URL}/?project={quote(asked['project'])}"
        return {"status": 200, "reply": {"url": url}} if _same_files(asked) and _shows_pages() else None
    if asked["path"] not in PATHS or not _same_files(asked):
        return None
    request = urllib.request.Request(URL + asked["path"], json.dumps(asked["body"]).encode(),
                                     {"Content-Type": "application/json", "X-Forma-Client": "forma-studio"})
    try:
        with urllib.request.urlopen(request, timeout=BUILD_TIMEOUT_S) as response:
            return {"status": response.status, "reply": json.load(response)}
    except urllib.error.HTTPError as error:
        try:
            return {"status": error.code, "reply": json.load(error)}
        except ValueError:
            return {"status": error.code, "reply": {"ok": False, "error": f"the GaryCAD service answered {error.code}"}}
    except (OSError, ValueError) as error:
        return {"status": 0, "reply": {"ok": False, "error": f"the GaryCAD service stopped answering: {error}",
                                       "hint": "Call gary_open to see whether the change was made, then try again."}}


def _shows_pages() -> bool:
    """The service can run without the studio's pages beside it."""
    try:
        with urllib.request.urlopen(URL + "/", timeout=2) as response:
            return response.headers.get_content_type() == "text/html"
    except OSError:
        return False


def _same_files(asked: dict) -> bool:
    """Another copy of GaryCAD may be running on its own folder. It is ours when it lists the same
    projects, written at the same moments."""
    theirs = _projects()
    if theirs is None:
        return False
    ours = dict(map(tuple, asked["modified"]))
    if asked["project"] in ours or asked["project"] in theirs:
        return theirs.get(asked["project"]) == ours.get(asked["project"])
    return any(theirs.get(name) == when for name, when in ours.items())


def _projects() -> dict | None:
    try:
        with urllib.request.urlopen(f"{URL}/forma/documents", timeout=2) as response:
            return {p["name"]: p["modified"] for p in json.load(response)["projects"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None
