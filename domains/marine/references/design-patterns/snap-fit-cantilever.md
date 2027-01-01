# Snap-Fit Cantilever Design Pattern

## Geometry
- Beam length: 5-10x beam thickness
- Deflection: 2-5% of beam length at hook
- Hook depth: 0.5-1.0mm (depends on material)
- Taper ratio: 0.5 (tip thickness = 50% of base)

## Material Selection
- PA12: best snap-fit material, 200% elongation
- PETG: good, 23% elongation
- ASA: acceptable, 30% elongation but UV stable
- PA-CF: too brittle for snap-fits
- TPU: too flexible for retention

## Strain Limits (single use vs repeated)
| Material | Single Use Max % | Repeated Use Max % |
|----------|-------------------|-------------------|
| PA12     | 8.0               | 4.0               |
| PETG     | 3.0               | 1.5               |
| ASA      | 3.5               | 1.8               |
| PLA      | 1.5               | 0.8               |

## Print Orientation
- Print beam along Z axis (layers perpendicular to deflection)
- NEVER print with layers parallel to deflection (will delaminate)
- 100% infill on snap features
- 3+ walls minimum

## OpenSCAD Pattern
```openscad
module cantilever_snap(length, base_t, hook_depth=0.8, taper=0.5) {
  tip_t = base_t * taper;
  // Tapered beam
  hull() {
    cube([base_t, base_t, 0.01]);
    translate([0, (base_t-tip_t)/2, length])
      cube([tip_t, tip_t, 0.01]);
  }
  // Hook
  translate([0, 0, length])
    cube([tip_t + hook_depth, tip_t, tip_t]);
}
```
