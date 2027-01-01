"""A stand-in for a language model: speaks as much of Ollama's and of OpenAI's way of asking as GaryCAD uses, on this computer only."""
from __future__ import annotations

import json
import re
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BOX = "from build123d import *\n\nwidth = {0}  # Width\ndepth = {1}  # Depth\nheight = {2}  # Height\n\n\ndef gen_step():\n    return Box(width, depth, height)\n"


def by_words(messages) -> str:
    """The answers studio/tests/browser/ask.browser.ts counts on. The stand-in service of the studio gives the same."""
    told = messages[1]["content"]
    asked = told.rsplit("CHANGE REQUESTED: ", 1)[-1]
    if slow := re.search(r"slowly ([\d.]+)", asked):
        time.sleep(float(slow[1]))
    if "impossible" in asked:
        return "from build123d import *\n\ndef gen_step():\n    return Boxx(1, 2, 3)\n"
    meant = "# EXPECTED_BBOX_MM: 40, 20, 10\n" if " about " in asked else ""
    return meant + BOX.format(40, 20, 11 if "CHANGE REQUESTED" in told else 6)


class ModelServer:
    """`answers` are given one after the other, the last one again and again: a text, (status, body), or a function
    that gets the messages and returns either."""

    def __init__(self, *answers, wait: float = 0, models=("coder:7b",)):
        self.answers, self.wait, self.models = list(answers), wait, list(models)
        self.asked: list[dict] = []
        self.keys: list = []        # what came as Authorization
        self.pace = 0.0             # seconds for each line it writes
        self.left = 0               # how many were hung up on before they had answered
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/v1/models":
                    self.reply(200, {"data": [{"id": name} for name in owner.models]})
                elif self.path == "/api/tags":
                    self.reply(200, {"models": [{"name": name} for name in owner.models]})
                elif self.path == "/api/ps":
                    self.reply(200, {"models": []})
                else:
                    self.reply(404, {"error": "no such page"})

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                openai = self.path == "/v1/chat/completions"
                owner.keys.append(self.headers.get("Authorization"))
                room = 10**6 if openai else request.get("options", {}).get("num_ctx", 4096)       # and like Ollama it refuses what has no room
                if sum(len(one["content"]) for one in request["messages"]) / 3.7 > room:
                    self.reply(400, {"error": "the request exceeds the available context size, try increasing it"})
                    return
                answer = owner.answers[min(len(owner.asked), len(owner.answers) - 1)]
                owner.asked.append(request)
                until = time.monotonic() + owner.wait
                while time.monotonic() < until:
                    if select.select([self.connection], [], [], 0.02)[0] and not self.connection.recv(1, socket.MSG_PEEK):
                        owner.left += 1
                        self.close_connection = True
                        return
                if callable(answer):
                    answer = answer(request["messages"])
                if isinstance(answer, tuple):
                    self.reply(*answer)
                    return
                if openai:
                    self.reply(200, {"choices": [{"message": {"role": "assistant", "content": answer}}]})
                    return
                self.send_response(200)
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                def give(line, done):
                    self.wfile.write(json.dumps({"message": {"role": "assistant", "content": line}, "done": done}).encode() + b"\n")
                try:
                    for line in answer.splitlines(keepends=True):
                        give(line, False)
                        time.sleep(owner.pace)
                    give("", True)
                except OSError:
                    owner.left += 1

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
