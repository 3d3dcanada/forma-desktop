"""GaryCAD Marine Domain — Reference Database Lookup CLI.

Query marine engineering reference data for materials, gaskets, fasteners,
heat-set inserts, cable glands, O-rings, print profiles, plumbing,
electrical, and rigging specs.

Usage:
    python domains/marine/scripts/lookup.py material ASA
    python domains/marine/scripts/lookup.py gasket IP67
    python domains/marine/scripts/lookup.py fastener M5 --type countersunk
    python domains/marine/scripts/lookup.py insert M5 --variant standard
    python domains/marine/scripts/lookup.py cable-gland PG13.5
    python domains/marine/scripts/lookup.py print-profile ASA
    python domains/marine/scripts/lookup.py plumbing through-hull
    python domains/marine/scripts/lookup.py electrical 10AWG
    python domains/marine/scripts/lookup.py rigging stanchion
    python domains/marine/scripts/lookup.py o-ring 3.5
"""

import argparse
import json
import os
import sys

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")


def load(filename):
    with open(os.path.join(DATA_DIR, filename)) as f:
        return json.load(f)


def dump(obj):
    print(json.dumps(obj, indent=2))


def lookup_material(query):
    data = load("materials.json")
    query_lower = query.lower()
    for m in data["materials"]:
        if m["name"].lower() == query_lower or query_lower in m.get("full_name", "").lower():
            dump(m)
            return
    matches = [m for m in data["materials"] if query_lower in m["name"].lower()]
    if matches:
        dump(matches)
    else:
        print(f"No material matching '{query}'. Available: {[m['name'] for m in data['materials']]}")


def lookup_gasket(query):
    data = load("gasket-specs.json")
    query_upper = query.upper()
    if query_upper in data.get("ip_ratings", {}):
        result = {"ip_rating": query_upper, **data["ip_ratings"][query_upper]}
        if "groove_geometry" in data:
            result["groove_geometry"] = data["groove_geometry"]
        dump(result)
    else:
        dump(data)


def lookup_fastener(query, fastener_type=None):
    data = load("metric-fasteners.json")
    query_upper = query.upper()

    type_map = {
        "hex": "hex_cap_screws_din912",
        "cap": "hex_cap_screws_din912",
        "nut": "hex_nuts_iso4032",
        "washer": "flat_washers_din125a",
        "countersunk": "countersunk_din7991",
        "pan": "pan_head_din7985",
        "nyloc": "nyloc_nuts_din985",
    }

    if fastener_type:
        key = type_map.get(fastener_type.lower())
        if key and key in data:
            matches = [f for f in data[key] if f.get("size", "").upper() == query_upper]
            if matches:
                dump(matches)
                return
            dump(data[key])
            return

    results = {}
    for key, items in data.items():
        if isinstance(items, list):
            matches = [f for f in items if f.get("size", "").upper() == query_upper]
            if matches:
                results[key] = matches
    if results:
        dump(results)
    else:
        print(f"No fastener matching '{query}'.")


def lookup_insert(query, variant=None):
    data = load("heat-set-inserts.json")
    query_upper = query.upper()
    matches = [i for i in data["inserts"] if i.get("size", "").upper() == query_upper]
    if variant:
        matches = [i for i in matches if i.get("variant", "").lower() == variant.lower()]
    if matches:
        dump(matches)
    else:
        print(f"No insert matching '{query}'. Available sizes: {sorted(set(i['size'] for i in data['inserts']))}")


def lookup_cable_gland(query):
    data = load("cable-glands.json")
    query_upper = query.upper()
    for category in ["pg_thread_din40430", "metric_thread_iso6588"]:
        if category in data:
            items = data[category]
            if isinstance(items, list):
                matches = [g for g in items if g.get("size", "").upper() == query_upper or g.get("thread", "").upper() == query_upper]
                if matches:
                    dump(matches)
                    return
            elif isinstance(items, dict):
                if query_upper in items:
                    dump(items[query_upper])
                    return
    dump(data)


def lookup_print_profile(query):
    data = load("print-profiles.json")
    query_lower = query.lower()
    for p in data.get("profiles", []):
        if p.get("material", "").lower() == query_lower:
            result = {
                "printer": data.get("printer"),
                "build_volume_mm": data.get("build_volume_mm"),
                "nozzle_diameter_mm": data.get("nozzle_diameter_mm"),
                **p,
            }
            dump(result)
            return
    available = [p["material"] for p in data.get("profiles", [])]
    print(f"No profile for '{query}'. Available: {available}")


def lookup_plumbing(query):
    data = load("marine-plumbing.json")
    query_lower = query.lower()
    results = {}
    for key, items in data.items():
        if query_lower in key.lower():
            results[key] = items
        elif isinstance(items, list):
            matches = [i for i in items if query_lower in json.dumps(i).lower()]
            if matches:
                results[key] = matches
    dump(results if results else data)


def lookup_electrical(query):
    data = load("marine-electrical.json")
    query_lower = query.lower()
    results = {}
    for key, items in data.items():
        if query_lower in key.lower():
            results[key] = items
        elif isinstance(items, list):
            matches = [i for i in items if query_lower in json.dumps(i).lower()]
            if matches:
                results[key] = matches
    dump(results if results else data)


def lookup_rigging(query):
    data = load("sailboat-rigging.json")
    query_lower = query.lower()
    results = {}
    for key, items in data.items():
        if query_lower in key.lower():
            results[key] = items
        elif isinstance(items, list):
            matches = [i for i in items if query_lower in json.dumps(i).lower()]
            if matches:
                results[key] = matches
    dump(results if results else data)


def lookup_oring(query):
    data = load("o-rings-gaskets.json")
    results = {}
    for key, items in data.items():
        if isinstance(items, list):
            matches = [i for i in items if query.lower() in json.dumps(i).lower()]
            if matches:
                results[key] = matches
        elif isinstance(items, dict) and query.lower() in json.dumps(items).lower():
            results[key] = items
    dump(results if results else data)


def main():
    parser = argparse.ArgumentParser(description="GaryCAD Marine Reference Lookup")
    parser.add_argument("category", choices=[
        "material", "gasket", "fastener", "insert", "cable-gland",
        "print-profile", "plumbing", "electrical", "rigging", "o-ring",
    ])
    parser.add_argument("query", help="Search query (material name, IP rating, size, etc.)")
    parser.add_argument("--type", dest="fastener_type", help="Fastener type filter (hex, countersunk, pan, nut, washer, nyloc)")
    parser.add_argument("--variant", help="Insert variant (short, standard, long)")
    args = parser.parse_args()

    dispatch = {
        "material": lambda: lookup_material(args.query),
        "gasket": lambda: lookup_gasket(args.query),
        "fastener": lambda: lookup_fastener(args.query, args.fastener_type),
        "insert": lambda: lookup_insert(args.query, args.variant),
        "cable-gland": lambda: lookup_cable_gland(args.query),
        "print-profile": lambda: lookup_print_profile(args.query),
        "plumbing": lambda: lookup_plumbing(args.query),
        "electrical": lambda: lookup_electrical(args.query),
        "rigging": lambda: lookup_rigging(args.query),
        "o-ring": lambda: lookup_oring(args.query),
    }

    dispatch[args.category]()


if __name__ == "__main__":
    main()
