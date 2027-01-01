# GaryCAD maker: base
# Gridfinity is Zack Freedman's open standard. Its sizes are from https://gridfinity.xyz/specification/ and, for the
# socket, https://snugfitcad.com/guides/gridfinity-dimensions
from build123d import *

fill = "squares"  # Made from
wide = 3  # How many squares wide
deep = 2  # How many squares deep
drawer_width = 150  # Width of the drawer
drawer_depth = 100  # Depth of the drawer
piece = "base"

SQUARE, CORNER = 42, 4
SOCKET = [(0, 2.85), (0.7, 2.15), (2.5, 2.15), (4.65, 0)]  # height, how far in


def gen_step():
    if fill == "drawer":  # as many squares as go in, and the rest is a rim
        across, along, width, depth = int(drawer_width // SQUARE), int(drawer_depth // SQUARE), drawer_width, drawer_depth
    else:
        across, along, width, depth = wide, deep, wide * SQUARE, deep * SQUARE
    levels = [Pos(0, 0, z) * RectangleRounded(SQUARE - 2 * inside, SQUARE - 2 * inside, CORNER - inside) for z, inside in SOCKET]
    steps = [loft([low, up], ruled=True) for low, up in zip(levels, levels[1:])]
    socket = steps[0] + steps[1:]
    plate = extrude(RectangleRounded(width, depth, CORNER), SOCKET[-1][0])
    return plate - [Pos((i - (across - 1) / 2) * SQUARE, (j - (along - 1) / 2) * SQUARE) * socket for i in range(across) for j in range(along)]
