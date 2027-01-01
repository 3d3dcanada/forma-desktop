# Waterproof Enclosure Design Pattern

## IP65 (Dust tight + water jets)
- Single gasket groove in lid perimeter
- Gasket: 2.62mm cord EPDM or TPU 95A printed
- Groove depth: 70-85% of cord diameter
- Groove width: 110-130% of cord diameter (static seal)
- Screw boss spacing: max 60mm, M3 minimum
- Wall thickness: 3mm minimum (ASA/PETG)

## IP67 (Dust tight + temporary submersion 1m/30min)
- Face seal gasket required
- Gasket compression: 20-30%
- Groove tolerance: +/-0.05mm
- Screw boss spacing: max 45mm, M3 minimum
- Cable entries: PG glands with neoprene seal
- Wall thickness: 3.5mm minimum

## IP68 (Continuous submersion)
- Double seal required
- Pressure equalization valve recommended
- Screw boss spacing: max 30mm, M4 minimum
- All cable entries: potted or double-sealed glands

## FDM Print Considerations
- Print orientation: lid face down for best sealing surface
- Layer lines perpendicular to gasket groove
- 100% infill on walls touching gasket
- Post-process: light sanding on sealing surfaces (400 grit)
- Material: ASA for UV exposure, PETG for interior
- Gasket: print TPU separately, press-fit into groove

## OpenSCAD Pattern
```openscad
// Gasket groove module
module gasket_groove(length, cord_dia=2.62, compression=0.20) {
  groove_depth = cord_dia * (1 - compression);
  groove_width = cord_dia * 1.2;
  translate([0, 0, -groove_depth])
    cube([length, groove_width, groove_depth]);
}
```
