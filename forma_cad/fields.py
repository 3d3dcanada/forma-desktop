"""Scalar fields for `forma_cad.sdf` (WO-127).

`strata` is R5's rock field (`u_tray_r5.py::_rockify5`) ported verbatim as a pure function of
position, so it can be handed to `sdf.displace` instead of being applied to vertices. The
numbers are R5's, and they are the record of what a 100 mm cliff needed:

- **the beds**: three sinusoids in z, sharpened toward a sawtooth so each stratum ends in a
  ledge with a lip rather than a sine;
- **the masses**: five long waves (13 to 110 mm) along random directions, so the face has
  buttresses and gullies rather than an even rash of bumps;
- **normalisation**: a sum of eight sinusoids is Gaussian-ish and clusters near zero — its
  standard deviation is about a quarter of its nominal range. That is why R4's "5 mm relief"
  delivered 1.2 mm and the face read as a brick. The field is divided by twice its own spread,
  measured on a calibration sample, and clipped to ±1.
- **terraces**: quantised to `terraces` bands and blended back at `mix`.

**`ramp` is the lever the tray board asked for and never got to use.** R5's terraces are a hard
`round`, so every riser is a vertical wall, and a vertical wall carved INTO the face is an
overhang the printer has to support: R5's mountain overhangs 26 % and wants 118 g of support
against the generated mountain's 5.8 %. `ramp` spreads each step over a fraction of its band, so
a riser leans back instead. `ramp=0` is R5 exactly; `ramp=1` is no terracing at all.

The field is parked for the tray by a decision of 2026-09-06 — the mountain is the generated
mesh, cut up, and nobody asked for a rock field. It is here because organic parts in general
need a field, and because these numbers cost a night to find.
"""
from __future__ import annotations

import math

import numpy as np

# R5's own: (wavelength mm, weight, sharpening exponent)
BEDS = ((19.0, 0.30, 2.2), (33.0, 0.22, 1.6), (7.5, 0.08, 1.0))
# R5's own: (wavelength mm, weight)
MASSES = ((110.0, 0.42), (78.0, 0.34), (52.0, 0.24), (26.0, 0.14), (13.0, 0.08))


def strata(seed: int = 5, terraces: int = 7, mix: float = 0.7, ramp: float = 0.0,
           beds=BEDS, masses=MASSES, bounds=None, calibration_points: int = 20000):
    """A rock-strata field: `f(P: (N,3)) -> (N,)` in [-1, 1], positive out of the face.

    `bounds` ((x0,y0,z0),(x1,y1,z1)) calibrates the normalisation immediately over that box;
    without it the field calibrates on the first batch it is given and then holds that value,
    so every later call is consistent with the first.
    """
    rng = np.random.default_rng(seed)
    bed_terms = [(lam, w, sharp, rng.uniform(-0.18, 0.18, size=2), rng.uniform(0, 2 * math.pi))
                 for lam, w, sharp in beds]
    mass_terms = []
    for lam, w in masses:
        d = rng.normal(size=3)
        d[2] *= 0.45
        d /= np.linalg.norm(d)
        mass_terms.append((lam, w, d, rng.uniform(0, 2 * math.pi)))
    wsum = sum(w for _, w, _ in beds) + sum(w for _, w in masses)
    state = {"scale": None}

    def raw(p: np.ndarray) -> np.ndarray:
        n = np.zeros(len(p))
        for lam, w, sharp, lean, phase in bed_terms:
            s = np.sin(2 * math.pi / lam * (p[:, 2] + lean[0] * p[:, 0] + lean[1] * p[:, 1])
                       + phase)
            n += w * np.sign(s) * np.abs(s) ** (1.0 / sharp)
        for lam, w, d, phase in mass_terms:
            n += w * np.sin(2 * math.pi / lam * (p @ d) + phase)
        return n / wsum

    if bounds is not None:
        lo = np.asarray(bounds[0], dtype=float)
        hi = np.asarray(bounds[1], dtype=float)
        sample = rng.uniform(lo, hi, size=(calibration_points, 3))
        state["scale"] = 2.0 * float(np.std(raw(sample))) + 1e-9

    def field(points) -> np.ndarray:
        p = np.asarray(points, dtype=float)
        if p.ndim == 1:
            p = p.reshape(1, 3)
        t = raw(p)
        if state["scale"] is None:
            state["scale"] = 2.0 * float(np.std(t)) + 1e-9
        t = np.clip(t / state["scale"], -1.0, 1.0)
        if terraces and mix:
            t = mix * _terrace(t, terraces, ramp) + (1.0 - mix) * t
        return t

    field.lambda_min = min([lam for lam, _, _ in beds] + [lam for lam, _ in masses])
    field.calibration = state
    return field


def _terrace(t: np.ndarray, terraces: int, ramp: float) -> np.ndarray:
    """Quantise to `terraces` bands. `ramp` (0..1) is the fraction of each band the riser is
    spread over: 0 gives R5's vertical wall, 1 gives no terracing at all.

    The geometry of it, from the blueprint: with dominant wavelength λ the field changes about
    2π/λ per mm, so a step of height Δ = amp/T spread over `ramp` spans Δz ≈ ramp·λ/2π, and the
    riser leans back to 45° once Δz ≥ Δ, i.e. ramp ≥ 2π·amp/(T·λ). For R5's numbers (λ=19, T=7,
    amp 2.5 out and 11 in) that is 0.12 outward and 0.52 inward: the inward carve is what drives
    the support, which is what the R5 face measured."""
    u = t * terraces
    base = np.floor(u)
    frac = u - base
    r = float(np.clip(ramp, 0.0, 1.0))
    if r <= 0.0:
        return np.round(u) / terraces
    s = np.clip((frac - (1.0 - r) / 2.0) / r, 0.0, 1.0)
    return (base + s) / terraces
