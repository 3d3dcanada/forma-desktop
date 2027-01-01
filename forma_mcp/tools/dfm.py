"""GaryCAD's shared local manufacturing review exposed to agents."""
import json


def register_dfm_tools(server, forma_root):
    @server.tool()
    def gary_dfm(path: str, process: str = "fdm") -> str:
        """Review STEP/mesh in mm for fdm (default), sheet_metal, cnc or injection_molding.
        Refuses unknown processes/files; returns measurements and unverified checks, never manufacturing approval.
        """
        from ..warm import call
        return json.dumps(call("forma_cad.dfm:review", path, process), allow_nan=False)
