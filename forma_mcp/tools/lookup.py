"""GaryCAD MCP — Marine domain lookup tools."""

import json
import os
import sys


def register_lookup_tools(server, forma_root):
    data_dir = os.path.join(forma_root, "domains", "marine", "data")
    scripts_dir = os.path.join(forma_root, "domains", "marine", "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    from lookup import (
        lookup_material,
        lookup_gasket,
        lookup_fastener,
        lookup_insert,
        lookup_cable_gland,
        lookup_print_profile,
        lookup_plumbing,
        lookup_electrical,
        lookup_rigging,
        lookup_oring,
    )

    CATEGORIES = {
        "material": {"fn": lookup_material, "desc": "Material properties (ASA, PETG, PA-CF, etc.)"},
        "gasket": {"fn": lookup_gasket, "desc": "Gasket/IP rating specs (IP67, IP65, etc.)"},
        "fastener": {"fn": lookup_fastener, "desc": "Metric fastener dimensions (M3, M5, etc.)"},
        "insert": {"fn": lookup_insert, "desc": "Heat-set insert specs (M3, M5, etc.)"},
        "cable-gland": {"fn": lookup_cable_gland, "desc": "Cable gland specs (PG13.5, M20, etc.)"},
        "print-profile": {"fn": lookup_print_profile, "desc": "Print profiles by material"},
        "plumbing": {"fn": lookup_plumbing, "desc": "Marine plumbing specs"},
        "electrical": {"fn": lookup_electrical, "desc": "Marine electrical specs"},
        "rigging": {"fn": lookup_rigging, "desc": "Sailboat rigging specs"},
        "o-ring": {"fn": lookup_oring, "desc": "O-ring and gasket dimensions"},
    }

    if not os.path.exists(os.path.join(data_dir, "print-profiles.json")):      # 3D3D's own printer: not in the public app
        del CATEGORIES["print-profile"]

    @server.tool()
    def gary_lookup(
        category: str,
        query: str,
        fastener_type: str = "",
        variant: str = "",
    ) -> str:
        """Query GaryCAD's marine engineering reference databases.

        Args:
            category: One of: material, gasket, fastener, insert, cable-gland,
                      print-profile, plumbing, electrical, rigging, o-ring,
                      fastener-model (a MODELLED screw/nut/washer/bearing/thread from
                      bd_warehouse: class, size string, head dimensions and a ready
                      build123d snippet; e.g. query "M6 socket head cap screw 20 mm long",
                      "M8 nut", "608 bearing", "M10x1.5 thread 30 long")
            query: Search term (material name, IP rating, size, thread spec, etc.)
            fastener_type: Filter for fastener category (hex, countersunk, pan, nut, washer, nyloc)
            variant: Filter for insert variant (short, standard, long)
        """
        if category == "fastener-model":
            # WO-117: the modelled part (bd_warehouse), not the dimension table.
            from ..warm import call
            r = call("forma_mcp.tools.fasteners:resolve", query)
            return json.dumps({"ok": bool(r.get("ok")), "result": r} if r.get("ok") else {"ok": False, **r})
        if category not in CATEGORIES:
            return json.dumps({
                "ok": False,
                "errors": [f"Unknown category '{category}'. Valid: {list(CATEGORIES.keys()) + ['fastener-model']}"],
            })

        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                if category == "fastener":
                    lookup_fastener(query, fastener_type or None)
                elif category == "insert":
                    lookup_insert(query, variant or None)
                else:
                    CATEGORIES[category]["fn"](query)

            output = buf.getvalue().strip()
            try:
                result = json.loads(output)
            except json.JSONDecodeError:
                result = output

            return json.dumps({"ok": True, "result": result})
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
