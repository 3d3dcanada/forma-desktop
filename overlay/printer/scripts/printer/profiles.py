"""GaryCAD Print Pipeline — Material profile loader.

Loads print profiles from the marine domain data and maps them
to PrusaSlicer CLI flags.
"""

import json
import os

# printer/profiles.py -> printer -> scripts -> printer -> overlay -> REPO ROOT. That is five
# dirname() calls, not four. With four this resolved to overlay/domains/..., which does not
# exist, so every get_profile() call raised FileNotFoundError and the whole slice pipeline was
# dead on any material.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))
PROFILES_PATH = os.path.join(_REPO_ROOT, "domains", "marine", "data", "print-profiles.json")


def load_profiles():
    if not os.path.exists(PROFILES_PATH):
        raise ValueError("GaryCAD has no print settings of its own here. Export the part and slice it in your slicer.")
    with open(PROFILES_PATH) as f:
        data = json.load(f)
    return data


def get_profile(material_name):
    data = load_profiles()
    profiles = data.get("profiles", {})
    if isinstance(profiles, dict):
        for name, p in profiles.items():
            if name.upper() == material_name.upper():
                result = dict(p)
                result["material"] = name
                return result
        raise ValueError(f"No profile for '{material_name}'. Available: {list(profiles.keys())}")
    for p in profiles:
        if p.get("material", "").upper() == material_name.upper():
            return p
    available = [p.get("material", "?") for p in profiles]
    raise ValueError(f"No profile for '{material_name}'. Available: {available}")


def profile_to_slicer_flags(profile):
    flags = []
    # PrusaSlicer's key is `temperature`, NOT `nozzle-temperature`. With the wrong name the
    # slicer does not error usefully: it prints its config-key help to stdout and exits, so
    # every slice this module produced failed with "PrusaSlicer failed:" and a stderr tail that
    # only contained the AppImage's own "is up to date" line. Verified against --help-fff on
    # PrusaSlicer 2.9.5.
    if "nozzle_c" in profile:
        flags.extend(["--temperature", str(profile["nozzle_c"])])
    elif "nozzle_temp_c" in profile:
        flags.extend(["--temperature", str(profile["nozzle_temp_c"])])

    if "bed_c" in profile:
        flags.extend(["--bed-temperature", str(profile["bed_c"])])
    elif "bed_temp_c" in profile:
        flags.extend(["--bed-temperature", str(profile["bed_temp_c"])])

    if "layer_height_mm" in profile:
        flags.extend(["--layer-height", str(profile["layer_height_mm"])])

    if "first_layer_mm" in profile:
        flags.extend(["--first-layer-height", str(profile["first_layer_mm"])])

    # Without a density PrusaSlicer reports "total filament used [g] = 0.00" and every mass
    # figure downstream is a zero that looks like a measurement.
    if "density_g_cm3" in profile:
        flags.extend(["--filament-density", str(profile["density_g_cm3"])])

    if "infill_pct" in profile:
        flags.extend(["--fill-density", f"{profile['infill_pct']}%"])

    if "speed_mm_s" in profile:
        flags.extend(["--perimeter-speed", str(profile["speed_mm_s"])])
    elif "print_speed_mm_s" in profile:
        flags.extend(["--perimeter-speed", str(profile["print_speed_mm_s"])])

    if "walls" in profile:
        flags.extend(["--perimeters", str(profile["walls"])])

    return flags
