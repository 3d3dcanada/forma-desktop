# Twelve parts, built and checked

Written by `benchmarks/parts_suite.py` on 2026-12-23: Linux x86_64, 4 CPUs, Python 3.12.3,
build123d 0.13.0. 12 of 12 parts are right: one valid solid for each body, volume within 0.5 % of a calculation by hand, closed STL.

Times are the median of 3 runs, from sending the first call to the last answer, on a server that is already warm.

| Part | Calls | FORMA, s | build123d alone, s | build123d-mcp, s | Size, mm | Volume, mm³ | By hand, mm³ | Off | Solids | Valid STEP | Closed STL | Faces |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Flange | 2 | 1.58 | 0.09 | 4.50 | 100 x 100 x 30 | 92,474.9 | 92,474.9 | 0.000 % | 1 | yes | yes | 9 cylinder, 3 plane, 2 cone |
| Enclosure with lid | 3 | 4.12 | 0.27 | 4.53 | 80 x 60 x 30; 80 x 60 x 5 | 27,801.8; 10,963.1 | 27,801.8; 10,963.1 | 0.000 % | 1 + 1 | yes | yes | 35 plane, 33 cylinder |
| L bracket, gusset, countersinks | 3 | 2.95 | 0.10 | 4.21 | 60 x 50 x 50 | 30,101.7 | 30,101.7 | 0.000 % | 1 | yes | yes | 11 plane, 8 cylinder, 4 cone |
| 20-tooth gear | 1 | 3.01 | 0.18 | 5.27 | 44 x 44 x 10 | 11,778.2 | 11,772.1 | 0.051 % | 1 | yes | yes | 41 cylinder, 40 extrusion, 2 plane |
| M8 x 30 bolt | 1 | 10.32 | 2.86 | 39.42 | 15.01 x 13 x 35.54 | 2,048.7 | 2,048.7 | 0.002 % | 1 | yes | yes | 9 plane, 7 cone, 4 bspline |
| M8 nut | 1 | 3.77 | 0.85 | 8.35 | 15.01 x 13 x 6.8 | 696.1 | 696.1 | 0.000 % | 1 | yes | yes | 12 cone, 8 plane, 6 cylinder, 4 bspline |
| Snap-fit box | 2 | 1.82 | 0.15 | 4.55 | 60 x 40 x 20; 60 x 40 x 14 | 11,418.9; 5,204.5 | 11,418.9; 5,204.5 | 0.000 % | 1 + 1 | yes | yes | 39 plane, 12 cylinder |
| Hinge | 3 | 2.13 | 0.17 | 4.30 | 35 x 40 x 10; 35 x 40 x 10; 8 x 42 x 8 | 4,324.8; 3,749.3; 885.9 | 4,324.8; 3,749.3; 885.9 | 0.000 % | 1 + 1 + 1 | yes | yes | 20 plane, 14 cylinder |
| Knob with M4 insert hole | 2 | 2.13 | 0.11 | 3.90 | 35.58 x 35.58 x 22 | 15,478.8 | 15,478.8 | 0.000 % | 1 | yes | yes | 26 cylinder, 4 plane |
| Phone stand | 3 | 2.66 | 0.13 | 4.24 | 80 x 70 x 89.46 | 81,671.7 | 81,671.7 | 0.000 % | 1 | yes | yes | 21 plane, 7 cylinder |
| Hose adapter, 19 to 13 mm | 2 | 1.48 | 0.04 | 4.22 | 26 x 26 x 48 | 7,484.0 | 7,484.0 | 0.000 % | 1 | yes | yes | 9 cone, 8 plane, 3 cylinder |
| Plate with 30 holes | 2 | 1.99 | 0.12 | 4.89 | 120 x 90 x 6 | 61,136.9 | 61,136.9 | 0.000 % | 1 | yes | yes | 34 cylinder, 6 plane |

## Notes

**Where FORMA is slower.** Everywhere, next to build123d alone: 1.5 to 4 s against 0.04 to 0.3 s for ordinary parts. For each step FORMA runs the code, builds the
saved script a second time from nothing to be sure that it gives the same part, measures it, writes the STEP file and draws four views. Next to
[build123d-mcp](https://github.com/pzfreo/build123d-mcp) 0.3.93 FORMA is quicker in this table only because the table asks both for a picture. Its picture takes it 3.5 to 6 s.
Without a picture build123d-mcp answers the first four parts in 0.1 to 0.3 s, and FORMA, which has no way to leave the picture out, is 10 to 20 times slower.
A thread is slow in all of them: the bolt takes FORMA 10 s, most of it for the thread's surfaces, which are built twice and then turned into triangles for the picture.

**The thread.** The M8 bolt used to come out as 26 separate solids and an STL with holes, because `bd_warehouse` leaves its thread as loose turns beside the shank
unless it is told to fuse them. Fusing them gave one solid in 5 to 6 s, and still a leaking STL. Cutting the groove along a helix either did nothing or leaked. FORMA now makes the threaded rod in
one piece: the slice across the axis of an ISO thread, pulled along the axis while it turns (`domains/mechanisms/threads.py`). That takes 0.1 to 0.2 s for the rod alone, gives one valid solid with a closed STL, and its
volume follows from the profile, which is how the table checks it. `forma_find` hands out this way for every screw and nut.

**By hand.** Each volume is worked out in `benchmarks/parts_suite.py` from the sizes alone, without a CAD kernel. The gear is 0.05 % off because its tooth sides are curves through a few exact points of the involute.
The bolt's head is 5.54 mm high: the table of `bd_warehouse` has the highest head ISO 4017 allows, not the nominal 5.3 mm.

**The STL files** are closed, and their volume is at most 0.83 % from the exact part, because flat triangles stand in for round faces.

Not measured: macOS, Windows, other CAD programs, and how well a language model writes the code. The code here is written by hand, so the table is about the tools and not about a model.
