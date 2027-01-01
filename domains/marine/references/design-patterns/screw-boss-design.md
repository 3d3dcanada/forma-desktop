# Screw Boss Design Pattern

## Heat-Set Insert Boss (Preferred for marine)
- Boss OD = insert OD + (2 * min_wall)
- Hole depth = insert length + 1mm (blind hole clearance)
- Hole diameter: see heat-set-inserts.json
- Draft angle: 0.5-1 degree on outer boss wall
- Fillet at base: 1mm radius minimum

## Self-Tapping Screw Boss
- Hole diameter: 85% of screw major diameter
- Boss OD: screw major diameter * 2.5
- Depth: 2x screw diameter minimum engagement
- Material: PETG or PA12 (ASA tends to crack)

## 45-Degree Slant Boss (FDM optimized)
- Uses Screw-Boss-OpenSCAD library
- Eliminates support material need
- 45-degree bridge angle for clean print
- Best for sidewall-mounted bosses

## Spacing Rules (by IP rating)
- IP65: max 60mm between bosses, M3 minimum
- IP67: max 45mm between bosses, M3 minimum  
- IP68: max 30mm between bosses, M4 minimum
- Corner bosses are mandatory for all ratings

## OpenSCAD Pattern
```openscad
module heat_set_boss(insert_size="M3", variant="standard") {
  // M3 standard: hole=4.0mm, OD=4.6mm, length=5.7mm, wall=3.0mm
  hole_d = 4.0;
  boss_od = 4.6 + 2 * 3.0; // 10.6mm
  depth = 5.7 + 1.0; // 6.7mm
  
  difference() {
    cylinder(d=boss_od, h=depth);
    cylinder(d=hole_d, h=depth);
  }
}
```
