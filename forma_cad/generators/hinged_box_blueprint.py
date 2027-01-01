"""GaryCAD Blueprint & CAD Generator: Product-Grade Hinged Organizer Box.

Features:
- Filleted Outer Corners (R=5.0mm) for ergonomic handling
- 6 Internal Storage Compartments (2 longitudinal + 1 transverse dividers)
- Front Snap-Latch Catch Lugs & Matching Flex Latch Tab
- 5 Interlocking Hinge Knuckles with 0.2mm axial clearance & pin bore hole
- Articulated Open Assembly (105 deg open lid position)
- Full ASME 2D Blueprint Set (DXF & PDF output)
"""
import os
import sys
import subprocess
import build123d as b

def build_hinged_box_components(
    output_dir: str,
    length: float = 100.0,
    width: float = 70.0,
    height: float = 35.0,
    wall: float = 3.0,
    floor: float = 3.0,
    hinge_r: float = 4.0,
    pin_r: float = 1.8,
    lid_t: float = 4.0,
    open_angle_deg: float = 105.0
):
    os.makedirs(output_dir, exist_ok=True)
    step_dir = os.path.join(output_dir, "STEP")
    dxf_dir = os.path.join(output_dir, "DXF")
    pdf_dir = os.path.join(output_dir, "PDF")
    for d in (step_dir, dxf_dir, pdf_dir):
        os.makedirs(d, exist_ok=True)

    corner_r = 5.0

    # ---------------------------------------------------------
    # 1. Build Base Solid
    # ---------------------------------------------------------
    with b.BuildPart() as base_builder:
        # Outer Body
        b.Box(length, width, height, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))
        b.fillet(base_builder.edges().filter_by(b.Axis.Z), radius=corner_r)

        # Inner Cavity Cutout
        with b.BuildSketch(b.Plane.XY.offset(floor)):
            b.Rectangle(length - 2 * wall, width - 2 * wall, align=(b.Align.CENTER, b.Align.CENTER))
        b.extrude(amount=-(height - floor + 1.0), mode=b.Mode.SUBTRACT)

        # Dividers (2 longitudinal along X, 1 transverse along Y -> 6 compartments)
        div_w = wall * 0.75
        with b.BuildSketch(b.Plane.XY.offset(floor)):
            b.Pos(-24.0, 0) * b.Rectangle(div_w, width - 2 * wall)
            b.Pos(24.0, 0) * b.Rectangle(div_w, width - 2 * wall)
            b.Rectangle(length - 2 * wall, div_w)
        b.extrude(amount=height - floor - 2.0, mode=b.Mode.ADD)

        # Box Rear Hinge Knuckles (indices 0, 2, 4)
        barrel_span = length * 0.8
        num_k = 5
        kw = barrel_span / num_k
        start_x = -barrel_span / 2.0 + kw / 2.0
        for idx in [0, 2, 4]:
            kx = start_x + idx * kw
            b.Pos(kx, width / 2.0, height) * b.Rot(0, 90, 0) * b.Cylinder(hinge_r, kw - 0.2)

        # Pin hole cut
        b.Pos(0, width / 2.0, height) * b.Rot(0, 90, 0) * b.Cylinder(pin_r, length + 10.0, mode=b.Mode.SUBTRACT)

        # Front Latch Catch Lug (Front face at Y = -width/2)
        b.Pos(0, -width / 2.0 - 1.5, height - 6.0) * b.Box(14.0, 3.0, 6.0, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))

    base_solid = base_builder.part

    # ---------------------------------------------------------
    # 2. Build Lid Solid (Separate Component)
    # ---------------------------------------------------------
    with b.BuildPart() as lid_builder:
        # Main Filleted Lid Plate
        b.Box(length, width, lid_t, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))
        b.fillet(lid_builder.edges().filter_by(b.Axis.Z), radius=corner_r)

        # Inner Perimeter Alignment Lip
        b.Box(length - 2 * wall - 0.5, width - 2 * wall - 0.5, 3.0, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MAX))

        # Lid Mating Hinge Knuckles (indices 1, 3)
        for idx in [1, 3]:
            kx = start_x + idx * kw
            b.Pos(kx, width / 2.0, 0) * b.Rot(0, 90, 0) * b.Cylinder(hinge_r, kw - 0.2)

        # Pin hole cut
        b.Pos(0, width / 2.0, 0) * b.Rot(0, 90, 0) * b.Cylinder(pin_r, length + 10.0, mode=b.Mode.SUBTRACT)

        # Front Flex Latch Tab
        b.Pos(0, -width / 2.0 - 2.0, -4.0) * b.Box(16.0, 3.5, 8.0, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))

    lid_solid = lid_builder.part

    # ---------------------------------------------------------
    # 3. Build Articulated Open Assembly Solid
    # ---------------------------------------------------------
    hinge_axis = b.Axis((0, width / 2.0, height), (1, 0, 0))
    lid_open_solid = lid_solid.rotate(hinge_axis, open_angle_deg)
    open_assembly_solid = base_solid + lid_open_solid

    # Export STEP files
    base_step = os.path.join(step_dir, "hinged_box_base.step")
    lid_step = os.path.join(step_dir, "hinged_box_lid.step")
    assembly_step = os.path.join(step_dir, "hinged_box_open_assembly.step")

    b.export_step(base_solid, base_step)
    b.export_step(lid_solid, lid_step)
    b.export_step(open_assembly_solid, assembly_step)

    print(f"[CAD] Exported product-grade STEP models to {step_dir}:")
    print(f"  - {base_step}")
    print(f"  - {lid_step}")
    print(f"  - {assembly_step}")

    # ---------------------------------------------------------
    # 4. Generate ASME Blueprint Drawings (DXF + PDF)
    # ---------------------------------------------------------
    blueprint_pkg_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "overlay", "blueprint", "scripts")
    python_bin = sys.executable

    drawings = [
        {
            "step": assembly_step,
            "dxf": os.path.join(dxf_dir, "hinged_box_open_assembly.dxf"),
            "title": "HINGED ORGANIZER BOX - OPEN ASSEMBLY",
            "views": "front,top,right,iso",
            "section": ""
        },
        {
            "step": assembly_step,
            "dxf": os.path.join(dxf_dir, "hinged_box_cross_section.dxf"),
            "title": "HINGED ORGANIZER BOX - CROSS SECTION",
            "views": "front,top,right,iso",
            "section": "y=0"
        },
        {
            "step": base_step,
            "dxf": os.path.join(dxf_dir, "hinged_box_base.dxf"),
            "title": "ORGANIZER BOX BASE (DIVIDERS & CAVITY)",
            "views": "front,top,right,iso",
            "section": ""
        },
        {
            "step": lid_step,
            "dxf": os.path.join(dxf_dir, "hinged_box_lid.dxf"),
            "title": "ORGANIZER BOX LID (HINGE & SEAM LIP)",
            "views": "front,top,right,iso",
            "section": ""
        }
    ]

    env = {**os.environ, "PYTHONPATH": blueprint_pkg_dir}

    for dwg in drawings:
        cmd = [
            python_bin, "-m", "blueprint",
            dwg["step"],
            "-o", dwg["dxf"],
            "--views", dwg["views"],
            "--sheet", "A3",
            "--title", dwg["title"],
            "--material", "PETG / Tough PLA",
            "--pdf"
        ]
        if dwg["section"]:
            cmd.extend(["--section", dwg["section"]])

        print(f"[Blueprint] Generating {dwg['title']}...")
        res = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if res.returncode != 0:
            print(f"[Blueprint Error] {res.stderr or res.stdout}")
        else:
            pdf_out = dwg["dxf"].replace(".dxf", ".pdf")
            print(f"  -> Created DXF: {dwg['dxf']}")
            if os.path.exists(pdf_out):
                print(f"  -> Created PDF: {pdf_out}")

    return assembly_step

if __name__ == "__main__":
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "projects", "hinged-box-blueprint")
    build_hinged_box_components(out_dir)
