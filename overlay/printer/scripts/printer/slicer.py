"""GaryCAD Print Pipeline — PrusaSlicer CLI wrapper.

Slices STL/3MF files to gcode using PrusaSlicer's command-line interface.
Material-specific profiles loaded from marine domain data.
"""

import os
import subprocess

from forma_cad import slicers

from .profiles import get_profile, profile_to_slicer_flags


def find_slicer():
    """PrusaSlicer, wherever forma_cad/slicers.py finds it: the one list of where slicers are."""
    return slicers.prusa()


def slice_file(input_path, output_path=None, material=None, extra_flags=None):
    slicer = find_slicer()
    if not slicer:
        raise FileNotFoundError(
            "PrusaSlicer not found. Install it, or set GARY_SLICER to the program."
        )

    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input file not found: {input_path}")

    if output_path is None:
        output_path = os.path.splitext(input_path)[0] + ".gcode"

    folder = os.path.dirname(os.path.abspath(output_path))
    cmd = [*slicers.command(slicer, folder), "--export-gcode", input_path, "--output", output_path]

    if material:
        profile = get_profile(material)
        cmd.extend(profile_to_slicer_flags(profile))

    if extra_flags:
        cmd.extend(extra_flags)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    # PrusaSlicer prints its real complaint (unknown config key, bad value) to STDOUT and only
    # incidental noise to stderr, so a stderr-only message reads as 'is up to date' and hides
    # the actual cause. Report both, and treat a missing output file as a failure even when the
    # return code is 0.
    if result.returncode != 0 or not os.path.exists(output_path):
        detail = (result.stderr or "").strip() or (result.stdout or "").strip()
        raise RuntimeError(f"PrusaSlicer failed (rc={result.returncode}): {detail[-500:]}")

    return {
        "output": output_path,
        "material": material,
        "slicer": slicer["argv"][0],
    }
