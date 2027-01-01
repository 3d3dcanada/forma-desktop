# GaryCAD

[![Latest release](https://img.shields.io/github/v/release/3d3dcanada/forma-desktop)](https://github.com/3d3dcanada/forma-desktop/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/3d3dcanada/forma-desktop/total)](https://github.com/3d3dcanada/forma-desktop/releases)
[![Checks](https://github.com/3d3dcanada/forma-desktop/actions/workflows/checks.yml/badge.svg)](https://github.com/3d3dcanada/forma-desktop/actions/workflows/checks.yml)
[![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-blue.svg)](LICENSE)

![A phone stand in GaryCAD, with one edge picked to be rounded](media/garycad.webp)

**GaryCAD** is 3D3D's free CAD app. It was called FORMA up to version 2.9.1. Build a part by hand
from ready shapes, sketch it, or describe it in words. You get exact CAD geometry (STEP), files to
print (STL), engineering blueprints, and a check for thin walls before you print.

Describing a part in words uses an AI you choose: OpenAI, Claude, Gemini, OpenRouter, LM Studio,
NVIDIA, Ollama, or any other service that speaks the OpenAI format. You bring your own key.
Building by hand needs no AI, no key and no account.

Created by **3D3D** (Randall Marshall, New Brunswick, Canada).

## Download

Grab the latest installer from **[Releases](../../releases)**, or from
**[downloads.3d3d.ca](https://downloads.3d3d.ca/)**, which picks the right one for you.
You can also use GaryCAD in the browser at **[garycad.3d3d.ca](https://garycad.3d3d.ca/)**, with a 3D3D account.

| Platform | Package |
|---|---|
| Windows | `.exe` (setup) or `.msi` |
| macOS, Apple Silicon (M1 and later) | `.dmg` with `aarch64` in its name |
| macOS, Intel | `.dmg` with `x64` in its name |
| Linux (Ubuntu / Debian) | `.deb` |

A universal binary that covers both Macs at once is not an option here: GaryCAD bundles a Python
runtime whose native CAD kernel wheels are published per architecture and not as universal
builds, so each architecture needs its own. That also keeps each download roughly half the size.

Install on Linux with `sudo apt install ./garycad_<version>_amd64.deb` and GaryCAD appears in your
app menu. It takes the place of FORMA. Closing the window shuts the whole app down; nothing keeps running in the background.

Builds are currently unsigned, so Windows and macOS may warn about an unknown publisher. On
Windows choose "More info" then "Run anyway"; on macOS right-click the app and choose Open.

### Coming from FORMA

GaryCAD opens the parts and settings you already have. On Windows and Mac, FORMA stays beside it until
you remove it. If the Windows uninstaller offers to delete the application data, leave that unticked:
GaryCAD keeps your parts in the same place.

## Use It From Your AI App

GaryCAD can also work inside Claude Code, Claude Desktop, Codex, Cursor, VS Code, Windsurf, Goose or Gemini CLI.
Your AI draws the part, and GaryCAD builds it, measures it and sends back a picture. Get [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```sh
git clone https://github.com/3d3dcanada/forma-desktop.git garycad
cd garycad
uvx --from . garycad setup
```

It asks which of your AI apps should have GaryCAD and shows what it writes. [The full guide](docs/FOR-AGENTS.md) has an example from start to finish and the limits.

## Build It From Source

All of GaryCAD's source is here. [INSTALL.md](INSTALL.md) has the steps to run it and the checks; [packaging](packaging/README.md) has the steps for an installer.

| Folder | What is in it |
|---|---|
| `forma_cad/` | The engine: shapes, edits, history, files in and out, print checks |
| `studio/` | The screen you work in |
| `desktop/`, `packaging/` | The app's window and its installers |
| `forma_mcp/`, `garycad/`, `skills-garycad/` | The tools an AI app uses |
| `nim/` | Writing a part from words, with the AI you choose |
| `overlay/` | Engineering drawings, printers and mould tools |
| `domains/` | 2,295 ready parts, size tables, threads and gears |
| `packages/`, `skills/` | Code by others that GaryCAD is built on ([VENDOR.md](VENDOR.md)) |

Some folders keep the name FORMA, because people's own scripts and settings use it.
The version in the browser adds 3D3D's sign-in and credits, and that part is not here.

## Provenance and credit

Much of GaryCAD builds on excellent open-source work. The vision and direction come from 3D3D:
pushing these together into the best possible solution for anybody in this space. Credit is
given where credit is due:

- [SketchForge-3D](https://github.com/Formsmith746/SketchForge-3D) (MIT), the interactive 3D editor the first versions were built on
- [text-to-cad "CAD Skills"](https://github.com/earthtojake/text-to-cad) (MIT), the CAD core; its repo also offers public **parts libraries** worth exploring
- [build123d](https://github.com/gumyr/build123d) + [cadquery-ocp](https://github.com/CadQuery/OCP) (Apache-2.0/LGPL), the parametric B-Rep kernel
- [Microsoft TRELLIS](https://github.com/microsoft/TRELLIS) (MIT), image and text to 3D generation
- three.js, manifold3d, occt-wasm, Tauri, for rendering, booleans, in-browser geometry, and the desktop shell

## Feedback

Input and feedback are genuinely welcome. [Open an issue](../../issues) and tell us what you
think, what's missing, or what you'd build with it.

## Contributing

Fixes and ideas are welcome. [How to send one](https://github.com/3d3dcanada/.github/blob/main/CONTRIBUTING.md). Report a security problem [in private](../../security/advisories/new).

## Licence

GaryCAD is free software under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0).
The open-source projects it builds on keep their own licences: [THIRD-PARTY.md](THIRD-PARTY.md) names each one.
