# GaryCAD's MCP server

`python -m forma_mcp` speaks MCP on stdin and stdout. It needs no account, no key, no GaryCAD window and no running service.

| File | What it does |
|---|---|
| `stdio.py`, `server.py` | A clean channel, the tool profile (`GARY_MCP_PROFILE=core` or `full`), the server |
| `tools/core.py`, `shop.py` | The eight core tools: what an agent reads, and the work behind them |
| `store.py`, `link.py`, `service.py` | The project's document, the one the studio shows, and the way to it: through a running GaryCAD service, else on the files |
| `session.py`, `codeline.py`, `spec.py`, `facts.py` | Steps and names that stay, an edit as a line of code, the saved spec, measuring |
| `card/` | The page `gary_look` offers to apps that support MCP Apps: the part in 3D, in one file that loads nothing |
| `picture.py`, `labels.py` | Pictures drawn from the kernel's own mesh, with the ids an edit takes |
| `warm.py`, `worker.py`, `limits.py` | The one CAD process that stays loaded, and what code may do in it |
| `tools/*.py`, `scene_local.py`, `contract.py` | The 27 tools of the full profile |

A part made with `gary_run` is a body whose source is one build123d script, `projects/<name>/source/<body>.py`, with the sizes that have a
name at the top. It runs without GaryCAD. `projects/<name>/STEP/<name>.step` holds every body where it stands. An agent's changes and a
person's are steps in one history, and either can undo the other's.

**When a person changes something**, the agent's next call that would change the part is held back once: the reply says in one line what
changed, shows the part as it is now, and changes nothing. Sent again, it goes through. A size set by hand stays when the agent sends its old
script again; a new number for it in the agent's code is taken as meant. `gary_edit script.set` changes it too.

## Installing

`uv` is the only thing needed first. The package is not on PyPI yet, so build it: `python scripts/build_mcp.py` puts two wheels and
`garycad.mcpb` in `dist/`. Then, with the full path of the wheel:

| | |
|---|---|
| `uvx --from <wheel> garycad setup` | finds the agent apps on this computer, shows each change and asks. `--print` only shows it, `--remove` takes it out |
| `uvx --from <wheel> garycad doctor` | builds a part and says what works and what is missing |
| `uvx --from <wheel> garycad` | the server itself; an agent app starts this |

`setup` knows Claude Code, Claude Desktop, Codex, Cursor, VS Code, Windsurf, Goose and Gemini CLI. It adds or changes only the entry `garycad`, takes out the `forma` it once was,
keeps a copy of the file first, and leaves alone a file it cannot read. Claude Desktop can also open `garycad.mcpb`.

The download is about 180 MB of packages, 68 MB of it the CAD kernel, and Python itself when there is none. `[parts]` adds 21 MB: 2,300 ready
STEP files. `[gen]` is for making a part from words with your own model key, `[printer]` for PrusaLink; an agent that writes the code
needs neither. On a Linux server without a desktop the CAD kernel also needs `libGL.so.1` (`apt install libgl1`), and `doctor` says so.

In a clone, `.mcp.json` starts the server for any agent opened in that folder: with the clone's `.venv` when there is one, else with `uv`.

| File | What it does |
|---|---|
| `setup.py`, `doctor.py`, `launch.py` | The two commands above, and the command line an app is given |
| `place.py` | Where projects go: the clone, or the same folder as the desktop app |
| `start.sh`, `start.py` | Starting from a clone, from any folder |
| `pdf.py`, `fonts/` | Drawings as PDF, at the exact sheet size, with their own letters |

## Code from an agent is code

`gary_run` and `gary_generate` run Python that a model wrote, on your computer, as you. These limits are on:

- **Time.** A call that runs over is stopped, 120 s unless the call says otherwise. The part stays as it was.
- **Memory.** At most 6 GB, or 60 % of the computer when that is less. `GARY_CODE_MEMORY_MB` changes it. Linux enforces it; on macOS and Windows it is checked twice a second.
- **Network and other programs.** Python in the part cannot open a connection or start a program. On Linux the process also gives up its network where the system allows that.
- **Writing.** Only inside GaryCAD's data folder and the temporary folder.

They stop accidents and ordinary misuse: an endless loop, a runaway pattern, a script that tries to download or delete something.
**They are not a sandbox.** The code can read any file you can read, and code written to break out could do so through native libraries.
Run GaryCAD in a container or a separate user account if you do not trust where the code comes from. `GARY_CODE_LIMITS=off` lifts the limits.

## Where the ideas came from

Named steps with snapshots follow [build123d-mcp](https://github.com/pzfreo/build123d-mcp); numbered versions, the spec a part must meet and
labelled pictures follow [agentcad](https://github.com/jdilla1277/agentcad). Both are Apache-2.0. Code taken from others is listed in `THIRD-PARTY.md`.
