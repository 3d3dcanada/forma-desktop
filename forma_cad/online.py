"""GaryCAD online: the same service in a member's own container on Cloudflare (online/README.md).

What only makes sense on a person's own computer is closed there. The disk of a container is gone when it sleeps, so
the Worker in front of it keeps every project as one tar: it asks for the stamps, takes the projects that changed, and
brings them back at the next start. The Worker never lets anybody else reach /forma/online/.
"""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tarfile
import tempfile

from . import document, paths
from .errors import InputError, NotFound

ON = os.environ.get("GARY_ONLINE") == "1"
CLOSED = {"/forma/provider/key", "/forma/document/slicer", "/forma/document/folder", "/forma/printer/status",
          "/forma/ollama/models", "/forma/ai/generate", "/forma/ai/edit", "/forma/ai/steps", "/forma/ai/from_drawing", "/forma/ai/trellis"}


class NotOnline(InputError):
    kind = "not_online"


def check(path: str) -> None:
    if ON and path in CLOSED:
        raise NotOnline("this does not work online", hint="GaryCAD on your own computer does it.")


def stamps() -> dict:
    """Every project with something that changes when one of its files does. What was built from them does not count."""
    found = {}
    for name in sorted(os.listdir(paths.PROJECTS_ROOT)):
        folder = os.path.join(paths.PROJECTS_ROOT, name)
        if not document.NAME_RE.fullmatch(name) or not os.path.isdir(folder):
            continue
        count = size = last = 0
        for here, folders, files in os.walk(folder):
            folders[:] = [one for one in folders if one != ".build"]
            for file in files:
                try:
                    of = os.stat(os.path.join(here, file))
                except FileNotFoundError:
                    continue        # replaced while we looked: the next stamp has it
                count, size, last = count + 1, size + of.st_size, max(last, of.st_mtime_ns)
        if count:                   # a folder with nothing in it is not a project yet
            found[name] = f"{count}-{size}-{last}"
    return {"ok": True, "projects": found}


def pack(project) -> str:
    """One project as a tar, for the caller to send and delete. Nobody can change the project while it is read. Of what was
    built from it only the bodies as they are now go along: the rest is made again from its steps when somebody goes back."""
    at = document.open_document(project)
    if not os.path.isdir(at.folder):
        raise NotFound(f"there is no project {at.name!r}")
    handle, made = tempfile.mkstemp(suffix=".tar")
    os.close(handle)
    try:
        with at.writing, at.lock, tarfile.open(made, "w") as tar:
            now = {f"./.build/{body['id']}-{body['rev']}" for body in at.bodies}

            def kept(one):
                built = one.name.startswith("./.build/") and "/".join(one.name.split("/")[:3]) not in now
                return None if built or one.name.endswith(("/.lock", ".new")) else one
            tar.add(at.folder, arcname=".", filter=kept)
    except BaseException:
        os.unlink(made)
        raise
    return made


def unpack(project, source, length: int) -> dict:
    """Bring a project back from its tar. It is there whole or not at all."""
    name = document.check_name(project)
    target = os.path.join(paths.PROJECTS_ROOT, name)
    if os.path.exists(target):
        raise InputError(f"there already is a project {name!r}")
    fresh = tempfile.mkdtemp(prefix=".back-", dir=paths.PROJECTS_ROOT)
    try:
        with tempfile.TemporaryFile() as file:
            left = length
            while left:
                part = source.read(min(left, 1 << 20))
                if not part:
                    raise InputError("the project did not arrive whole")
                file.write(part)
                left -= len(part)
            file.seek(0)
            with tarfile.open(fileobj=file, mode="r:") as tar:
                tar.extractall(fresh, filter="data")
        os.rename(fresh, target)
    except BaseException:
        shutil.rmtree(fresh, ignore_errors=True)
        raise
    return {"ok": True, "name": name}


# ---- for the AI that builds here: it runs in the Worker (online/src/agent.ts) and works with the same steps as everybody ----

def picture(project) -> bytes:
    """The whole project from four sides, in its own colours: what the AI looks at before it says that it is done."""
    import numpy as np
    from forma_mcp import picture as draw

    from . import bodies

    at = document.open_document(project)
    at.refresh()
    with at.lock:
        now = [body for body in at.bodies if body.get("visible", True) and not body.get("hole")]
    if not now:
        raise NotFound("there is nothing to look at yet")
    meshes = []
    for body in now:
        # The very triangles that are on the screen, turned and moved as the body is.
        drawn, place = bodies.unpack(at.mesh(body["id"], body["rev"])), body["transform"]
        turn = np.asarray(document.rotation(place["rot"]), dtype=float).T
        points, lines = (drawn[key].astype(float) @ turn + place["pos"] for key in ("positions", "edgePoints"))
        header, index = drawn["header"], drawn["index"].astype(int)
        meshes.append(draw.Mesh(points[index], (drawn["normals"].astype(float) @ turn)[index], np.zeros(len(index), dtype=np.int32),
                                [(0, lines[edge["first"]:edge["first"] + edge["count"]]) for edge in header["edges"]]))
    colours = [tuple(int(body["color"][i:i + 2], 16) for i in (1, 3, 5)) for body in now]
    with tempfile.TemporaryDirectory() as folder:
        with open(draw.save(draw.sheet(draw.joined(meshes), colours=colours), os.path.join(folder, "sheet.png")), "rb") as file:
            return file.read()


# -- the start of the container -----------------------------------------------

def step_down() -> None:
    """From root to the user the member's files belong to."""
    import pwd

    who = pwd.getpwnam(os.environ["GARY_USER"])
    os.setgroups([])
    os.setresgid(who.pw_gid, who.pw_gid, who.pw_gid)
    os.setresuid(who.pw_uid, who.pw_uid, who.pw_uid)
    os.umask(0o077)


def main() -> None:
    """The container starts here, as root. This process becomes the warm one that worker.py forks from, because only root can
    put a stranger's script apart (apart.py). The service is its child, as the user of the member's files. When either
    ends, so does the container, and the next click starts another."""
    from . import worker

    ours, theirs = socket.socketpair()
    if os.fork() == 0:
        ours.close()
        step_down()
        os.set_inheritable(theirs.fileno(), True)
        os.environ[worker.ROOTED] = str(theirs.fileno())
        os.execv(sys.executable, [sys.executable, "-m", "forma_cad.service"])
    theirs.close()
    os.set_inheritable(ours.fileno(), True)
    os.execve(sys.executable, [sys.executable, "-m", "forma_cad.worker", "fork", str(ours.fileno())], {**os.environ, **worker._environment()})


if __name__ == "__main__":
    main()
