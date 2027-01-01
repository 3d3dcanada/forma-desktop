"""GaryCAD Print Pipeline — PrusaLink HTTP client.

Controls Prusa Core ONE L printer via PrusaLink local API.
Endpoints: status, files, upload, print.
"""

import os

import httpx

DEFAULT_HOST = os.environ.get("PRUSALINK_HOST", "http://192.168.1.100")
DEFAULT_API_KEY = os.environ.get("PRUSALINK_API_KEY", "")


def _client(host=None, api_key=None):
    h = host or DEFAULT_HOST
    k = api_key or DEFAULT_API_KEY
    headers = {"X-Api-Key": k} if k else {}
    return httpx.Client(base_url=h, headers=headers, timeout=30.0)


def status(host=None, api_key=None):
    with _client(host, api_key) as c:
        r = c.get("/api/v1/status")
        r.raise_for_status()
        return r.json()


def files(host=None, api_key=None, storage="local"):
    with _client(host, api_key) as c:
        r = c.get(f"/api/v1/storage/{storage}")
        r.raise_for_status()
        return r.json()


def upload(filepath, host=None, api_key=None, storage="local"):
    filename = os.path.basename(filepath)
    with _client(host, api_key) as c:
        with open(filepath, "rb") as f:
            r = c.put(
                f"/api/v1/storage/{storage}/{filename}",
                content=f.read(),
                headers={"Content-Type": "application/octet-stream"},
            )
        r.raise_for_status()
        return {"status": "uploaded", "file": filename, "storage": storage}


def start_print(filename, host=None, api_key=None, storage="local"):
    with _client(host, api_key) as c:
        r = c.post(
            "/api/v1/print",
            json={"path": f"/{storage}/{filename}"},
        )
        r.raise_for_status()
        return {"status": "printing", "file": filename}
