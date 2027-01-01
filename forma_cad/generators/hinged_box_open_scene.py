"""Populate GaryCAD Studio scene for hinged-organizer-box with filleted corners & front snap latch.
"""
from forma_cad.scene import Project

def build_open_hinged_box_scene(project_dir: str):
    proj = Project(project_dir, "hinged-organizer-box")
    proj.features = []

    length, width, height = 100.0, 70.0, 35.0
    wall, floor = 3.0, 3.0
    cavity_l, cavity_w, cavity_h = length - 2*wall, width - 2*wall, height - floor
    hinge_r, pin_r = 4.0, 1.8
    lid_t = 4.0

    # 1. Main Box Outer Body (Rounded Box primitive)
    proj.add_feature(
        "rounded_box",
        params={"size": [length, width, height], "radius": 5.0},
        transform={"pos": [0, 0, height / 2.0]},
        mode="add"
    )

    # 2. Hollow Cavity Cutout
    proj.add_feature(
        "rounded_box",
        params={"size": [cavity_l, cavity_w, cavity_h], "radius": 2.0},
        transform={"pos": [0, 0, floor + cavity_h / 2.0 + 0.1]},
        mode="cut"
    )

    # 3. Longitudinal Divider 1 (-24mm X)
    proj.add_feature(
        "box",
        params={"size": [wall * 0.75, cavity_w, cavity_h - 2.0]},
        transform={"pos": [-24.0, 0, floor + (cavity_h - 2.0) / 2.0]},
        mode="add"
    )

    # 4. Longitudinal Divider 2 (+24mm X)
    proj.add_feature(
        "box",
        params={"size": [wall * 0.75, cavity_w, cavity_h - 2.0]},
        transform={"pos": [24.0, 0, floor + (cavity_h - 2.0) / 2.0]},
        mode="add"
    )

    # 5. Transverse Divider (Y = 0)
    proj.add_feature(
        "box",
        params={"size": [cavity_l, wall * 0.75, cavity_h - 2.0]},
        transform={"pos": [0, 0, floor + (cavity_h - 2.0) / 2.0]},
        mode="add"
    )

    # 6. Front Snap Catch Lug on Box Base
    proj.add_feature(
        "box",
        params={"size": [14.0, 3.0, 6.0]},
        transform={"pos": [0, -width / 2.0 - 1.5, height - 3.0]},
        mode="add"
    )

    # 7. Box Hinge Barrels (Outer barrels on Box base: indices 0, 2, 4)
    hinge_y = width / 2.0
    hinge_z = height
    barrel_span = length * 0.8
    num_knuckles = 5
    knuckle_w = barrel_span / num_knuckles
    start_k_x = -barrel_span / 2.0 + knuckle_w / 2.0

    for idx in [0, 2, 4]:
        kx = start_k_x + idx * knuckle_w
        proj.add_feature(
            "cylinder",
            params={"radius": hinge_r, "height": knuckle_w - 0.2},
            transform={
                "pos": [kx, hinge_y, hinge_z],
                "rot": {"x": 0, "y": 90, "z": 0}
            },
            mode="add"
        )

    # 8. Pin Hole Cut through Box Barrels
    proj.add_feature(
        "cylinder",
        params={"radius": pin_r, "height": length + 10.0},
        transform={
            "pos": [0, hinge_y, hinge_z],
            "rot": {"x": 0, "y": 90, "z": 0}
        },
        mode="cut"
    )

    # 9. Articulated Open Lid Plate (Tilted 75 deg back, positioned to reveal interior)
    proj.add_feature(
        "rounded_box",
        params={"size": [length, width, lid_t], "radius": 5.0},
        transform={
            "pos": [0, width / 2.0 + 35.0, height + 35.0],
            "rot": {"x": 75, "y": 0, "z": 0}
        },
        mode="add"
    )

    # 10. Lid Alignment Lip
    proj.add_feature(
        "box",
        params={"size": [cavity_l - 0.5, cavity_w - 0.5, 3.0]},
        transform={
            "pos": [0, width / 2.0 + 28.0, height + 28.0],
            "rot": {"x": 75, "y": 0, "z": 0}
        },
        mode="add"
    )

    # 11. Front Flex Latch Tab on Lid
    proj.add_feature(
        "box",
        params={"size": [16.0, 3.5, 8.0]},
        transform={
            "pos": [0, width / 2.0 + 48.0, height + 48.0],
            "rot": {"x": 75, "y": 0, "z": 0}
        },
        mode="add"
    )

    # 12. Lid Mating Hinge Barrels
    for idx in [1, 3]:
        kx = start_k_x + idx * knuckle_w
        proj.add_feature(
            "cylinder",
            params={"radius": hinge_r, "height": knuckle_w - 0.2},
            transform={
                "pos": [kx, hinge_y, hinge_z],
                "rot": {"x": 0, "y": 90, "z": 0}
            },
            mode="add"
        )

    proj.save()
    print(f"Successfully saved product-grade open hinged box scene with {len(proj.features)} features to {proj.scene_json}")

if __name__ == "__main__":
    import os, sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    build_open_hinged_box_scene(root)
