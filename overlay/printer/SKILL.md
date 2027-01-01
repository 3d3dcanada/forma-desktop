---
name: printer
description: 3D print pipeline for Prusa Core ONE L. Slice STL/3MF with material-matched profiles, upload gcode via PrusaLink, monitor and control printing. Use when the user wants to slice, upload, or print a part.
---

# Print Pipeline

## Use this skill when

The user wants to slice a model, upload gcode, check printer status, or start a print job on the Prusa Core ONE L.

## CLI

```bash
.venv/bin/python printer/scripts/printer status
.venv/bin/python printer/scripts/printer files
.venv/bin/python printer/scripts/printer slice model.stl --material ASA -o model.gcode
.venv/bin/python printer/scripts/printer upload model.gcode
.venv/bin/python printer/scripts/printer print model.gcode
```

## Environment

Set PrusaLink connection:
```bash
export PRUSALINK_HOST=http://192.168.1.100
export PRUSALINK_API_KEY=your-api-key
```

## Material profiles

Profiles loaded from `domains/marine/data/print-profiles.json`.
Maps material properties to PrusaSlicer CLI flags.

## PrusaSlicer

Requires PrusaSlicer installed:
- `apt install prusa-slicer`
- Or download AppImage to `~/PrusaSlicer.AppImage`

Run `prusa-slicer --help-fff` for current CLI flags.
