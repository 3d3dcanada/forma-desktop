#!/usr/bin/env python3
"""What GaryCAD costs an agent in tokens: the tool list, and every reply of a normal session.

    uv run --no-project --with "anthropic==0.38.0" --with "tokenizers<0.21" benchmarks/tokens.py [--profile full]

anthropic 0.38.0 is the last release that carries a tokenizer (of an older Claude model), so the count
needs no account and no network. Newer models count a little differently. Pictures are counted as
width x height / 750, as Anthropic's vision guide does.
"""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from anthropic._tokenizers import sync_get_tokenizer  # noqa: E402
from forma_mcp.stdio_client import StdioClient, text_of  # noqa: E402
import mcp_smoke  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--profile", default="core", choices=("core", "full"))
    parser.add_argument("--python", default=str(ROOT / ".venv/bin/python"), help="the Python GaryCAD is installed in")
    options = parser.parse_args()
    encoder = sync_get_tokenizer()

    def count(text: str) -> int:
        return len(encoder.encode(text).ids)

    with tempfile.TemporaryDirectory() as tmp:
        env = {"GARY_DATA_DIR": tmp, "GARY_MCP_PROFILE": options.profile, "GARY_SERVICE_URL": "http://127.0.0.1:9",
               "PRUSALINK_HOST": "", "XDG_CONFIG_HOME": tmp + "/config"}
        with StdioClient([options.python, "-m", "forma_mcp"], env=env, cwd=str(ROOT)) as client:
            listed = [{"name": t["name"], "description": t.get("description", ""), "input_schema": t["inputSchema"]} for t in client.tools()]
            sizes = {t["name"]: count(json.dumps(t, separators=(",", ":"), ensure_ascii=False)) for t in listed}
            words = count(client.info.get("instructions", ""))
            print(f"{options.profile} profile: {len(listed)} tools, {sum(sizes.values())} tokens; server instructions {words} tokens")
            print("  " + ", ".join(f"{name} {n}" for name, n in sizes.items()))
            calls = (mcp_smoke.core_calls if options.profile == "core" else mcp_smoke.full_calls)(Path(tmp).resolve())
            most = 0
            for name, arguments, _ in calls:
                result = client.call(name, arguments)
                text, picture = count(text_of(result)), 0
                for part in result["content"]:
                    if part["type"] == "image":
                        width, height = struct.unpack(">II", base64.b64decode(part["data"])[16:24])
                        picture += round(width * height / 750)
                most = max(most, text + picture)
                print(f"  {name:22s} text {text:5d}  picture {picture:4d}  total {text + picture:5d}")
            print(f"largest reply: {most} tokens")


if __name__ == "__main__":
    main()
