"""A change to the document goes through the GaryCAD service when it runs, so that open windows hear of
it at once and one program holds the kernel's work. Without a service it is made here, on the same
files and under the same lock.

The CAD process has no network, so the server process that started it does the asking (see `ask` in
forma_mcp/worker.py and forma_mcp/service.py)."""
from __future__ import annotations

import os

from forma_cad import document as documents
from forma_cad.errors import OpError
from forma_cad.paths import PROJECTS_ROOT

from . import worker


def op(document, project: str, one: dict, label: str, base_rev: int) -> dict:
    body = {"project": project, **one, "actor": "agent", "label": label or None, "baseRev": base_rev}
    reply = _ask("/forma/document/op", body, project)
    if reply is not None:
        return reply
    return document.op(one["op"], one.get("body"), one.get("args"), actor="agent", label=label or None, base_rev=base_rev)


def bring_in(project: str, filename: str, data: bytes) -> dict:
    import base64
    reply = _ask("/forma/document/import", {"project": project, "filename": filename, "actor": "agent",
                                            "data_b64": base64.b64encode(data).decode()}, project)
    return reply if reply is not None else documents.bring_in(project, filename, data, "agent")


def address(project: str) -> str | None:
    """Where the studio shows this project, when it runs on these same files."""
    answer = worker.ask({"path": "/", "project": project, "modified": _modified(project)}) if worker.can_ask() else None
    return answer["reply"]["url"] if answer else None


def _ask(path: str, body: dict, project: str) -> dict | None:
    """The service's reply, or None when there is no service working on these same files."""
    if not worker.can_ask():
        return None
    answer = worker.ask({"path": path, "body": body, "project": project, "modified": _modified(project)})
    if answer is None:
        return None
    if answer["status"] == 409:
        raise documents.Conflict(answer["reply"].get("rev"))
    reply = answer["reply"]
    if not reply.get("ok"):
        raise OpError(reply.get("error") or "the GaryCAD service refused the change", hint=reply.get("hint"))
    return reply


def _modified(project: str) -> list:
    """[[project, when its document was written]], this one and the newest few, to know the service by."""
    listed = documents.listing()["projects"]
    near = [p for p in listed if p["name"] == project] + [p for p in listed if p["name"] != project][:5]
    return [[p["name"], p["modified"]] for p in near] if os.path.isdir(PROJECTS_ROOT) else []
