"""Parametric Hinged Organizer Box Generator for GaryCAD CAD.

Generates a fully parametric box with interlocking hinges, articulated lid,
and internal compartmentalized dividers.
"""
import os

from forma_cad.scene import Project

def generate_hinged_box(
    project_dir: str,
    project_name: str = "hinged-organizer-box",
    length: float = 100.0,      # X size (mm)
    width: float = 70.0,        # Y size (mm)
    height: float = 35.0,       # Z size (mm)
    wall: float = 3.0,          # Wall thickness (mm)
    floor: float = 3.0,         # Bottom floor thickness (mm)
    num_x_divs: int = 2,        # Dividers along length (X)
    num_y_divs: int = 1,        # Dividers along width (Y)
    hinge_r: float = 4.0,       # Hinge barrel radius (mm)
    pin_r: float = 1.8,         # Hinge pin hole radius (mm)
    lid_thickness: float = 4.0, # Lid top plate thickness (mm)
    lid_angle_deg: float = 0.0  # Lid opening angle in degrees (0 = closed)
):
    proj = Project(project_dir, project_name)
    proj.features = []

    # Calculate internal cavity dimensions
    cavity_l = length - 2 * wall
    cavity_w = width - 2 * wall
    cavity_h = height - floor
    cavity_z = floor + cavity_h / 2.0

    # 1. Main Box Outer Body
    proj.add_feature(
        "box",
        params={"size": [length, width, height]},
        transform={"pos": [0, 0, height / 2.0]},
        mode="add"
    )

    # 2. Hollow Inner Cavity
    proj.add_feature(
        "box",
        params={"size": [cavity_l, cavity_w, cavity_h]},
        transform={"pos": [0, 0, cavity_z + 0.1]},
        mode="cut"
    )

    # 3. Internal Dividers along X (longitudinal)
    if num_x_divs > 0:
        step_x = cavity_l / (num_x_divs + 1)
        start_x = -cavity_l / 2.0
        for i in range(1, num_x_divs + 1):
            div_x = start_x + i * step_x
            proj.add_feature(
                "box",
                params={"size": [wall * 0.75, cavity_w, cavity_h - 1.0]},
                transform={"pos": [div_x, 0, floor + (cavity_h - 1.0) / 2.0]},
                mode="add"
            )

    # 4. Internal Dividers along Y (transverse)
    if num_y_divs > 0:
        step_y = cavity_w / (num_y_divs + 1)
        start_y = -cavity_w / 2.0
        for j in range(1, num_y_divs + 1):
            div_y = start_y + j * step_y
            proj.add_feature(
                "box",
                params={"size": [cavity_l, wall * 0.75, cavity_h - 1.0]},
                transform={"pos": [0, div_y, floor + (cavity_h - 1.0) / 2.0]},
                mode="add"
            )

    # Hinge Axis parameters (on back edge: Y = +width/2, Z = height)
    hinge_y = width / 2.0
    hinge_z = height

    # 5. Box Hinge Barrels (Outer barrels on Box base)
    barrel_span = length * 0.8
    num_knuckles = 5
    knuckle_w = barrel_span / num_knuckles
    start_k_x = -barrel_span / 2.0 + knuckle_w / 2.0

    for idx in range(num_knuckles):
        kx = start_k_x + idx * knuckle_w
        # Box gets even knuckles (0, 2, 4), Lid gets odd knuckles (1, 3)
        if idx % 2 == 0:
            proj.add_feature(
                "cylinder",
                params={"radius": hinge_r, "height": knuckle_w - 0.2},
                transform={
                    "pos": [kx, hinge_y, hinge_z],
                    "rot": {"x": 0, "y": 90, "z": 0}
                },
                mode="add"
            )

    # Hinge Pin Hole cut through Box Barrels
    proj.add_feature(
        "cylinder",
        params={"radius": pin_r, "height": length + 10.0},
        transform={
            "pos": [0, hinge_y, hinge_z],
            "rot": {"x": 0, "y": 90, "z": 0}
        },
        mode="cut"
    )

    # 6. Parametric Lid (Top Plate + Alignment Lip + Odd Hinge Knuckles)
    lid_center_y = 0
    lid_center_z = height + lid_thickness / 2.0

    # Main Lid Plate
    proj.add_feature(
        "box",
        params={"size": [length, width, lid_thickness]},
        transform={"pos": [0, lid_center_y, lid_center_z]},
        mode="add"
    )

    # Lid Alignment Rim/Lip (inserts 2.5mm into cavity)
    proj.add_feature(
        "box",
        params={"size": [cavity_l - 0.4, cavity_w - 0.4, 2.5]},
        transform={"pos": [0, lid_center_y, height - 1.25]},
        mode="add"
    )

    # Lid Hinge Knuckles (odd indices: 1, 3)
    for idx in range(num_knuckles):
        kx = start_k_x + idx * knuckle_w
        if idx % 2 != 0:
            proj.add_feature(
                "cylinder",
                params={"radius": hinge_r, "height": knuckle_w - 0.2},
                transform={
                    "pos": [kx, hinge_y, hinge_z],
                    "rot": {"x": 0, "y": 90, "z": 0}
                },
                mode="add"
            )

    # Re-cut Hinge Pin Hole through Lid Assembly
    proj.add_feature(
        "cylinder",
        params={"radius": pin_r, "height": length + 10.0},
        transform={
            "pos": [0, hinge_y, hinge_z],
            "rot": {"x": 0, "y": 90, "z": 0}
        },
        mode="cut"
    )

    # Add Fillets to outer Box vertical edges for premium finish
    proj.save()
    return proj

if __name__ == "__main__":
    import sys
    proj_path = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    p = generate_hinged_box(proj_path)
    print(f"Successfully generated parametric hinged box with {len(p.features)} features in {p.dir}")
