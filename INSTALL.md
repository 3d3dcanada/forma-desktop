# Running GaryCAD From Its Source

You need Python 3.12, Node 22 and git. From the top folder, on Linux:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock-linux.txt
.venv/bin/python -m pip install -r requirements-dev.txt
rm -f .venv/lib/python3.12/site-packages/cad.pth   # see forma_cad/cadgen_privacy.py
(cd studio && npm ci && npm run export)
.venv/bin/python -m forma_cad.service
```

Then open http://127.0.0.1:4193. On Windows and macOS install `requirements.txt` instead of the Linux list.
If the GaryCAD app is open it already uses port 4193: close it first, or set `GARY_CAD_PORT`.

`desktop/` is the app's window (Tauri), and `packaging/README.md` says how the installers are built.

## The Checks

```sh
.venv/bin/python -m forma_cad.selfcheck
.venv/bin/python -m unittest discover -s forma_cad/tests -t .
.venv/bin/python -m unittest discover -s nim/tests -t .
.venv/bin/python -m unittest discover -s forma_mcp/tests -t .
(cd studio && npm run typecheck && npm test)
```

GitHub runs the same ones on every pull request.

## Asking a model from inside the studio

Optional. It takes an NVIDIA NIM key (`.venv/bin/python -m nim config set NVIDIA_API_KEY ...`) a local [Ollama](https://ollama.com), or any service that speaks OpenAI's way (OpenAI, Claude, Gemini, OpenRouter, LM Studio): set `GARY_AI_URL`, then `GARY_AI_MODEL` and `GARY_AI_KEY`. In the app the same is under Ask, Models.
