# Heat-Set Insert Boss Design Pattern

## Boss Dimensions
- Boss outer diameter = insert_OD + (2 * min_wall_thickness)
- Hole diameter = from heat-set-inserts.json lookup
- Hole depth = insert_length + 1mm
- Base fillet radius = 1mm minimum (stress concentration)

## Quick Reference (most common)
| Insert | Hole Dia | Boss OD | Hole Depth | Min Wall |
|--------|----------|---------|------------|----------|
| M3 std | 4.0mm    | 10.6mm  | 6.7mm      | 3.0mm    |
| M4 std | 5.6mm    | 12.6mm  | 9.1mm      | 3.5mm    |
| M5 std | 6.4mm    | 15.5mm  | 10.5mm     | 4.0mm    |

## Installation
- Soldering iron with dedicated tip (not regular soldering tip)
- Temperature: 200-220C for PETG, 230-250C for ASA
- Push straight in, don't angle
- Insert should sit 0.1-0.2mm below surface when installed
- Let cool before applying load

## Print Settings
- 100% infill within 2mm of insert hole
- 4+ walls around boss
- Print boss vertically (hole along Z axis)
- Boss base must be well-bonded to wall (fillet helps)

## Material Compatibility
| Material | Pull-out Strength | Notes |
|----------|-------------------|-------|
| ASA      | Excellent         | Primary marine choice |
| PETG     | Good              | Slightly lower than ASA |
| PA-CF    | Excellent         | Highest pull-out |
| PA12     | Good              | Flexible, may deform |
| TPU      | Poor              | Not recommended |

## Common Mistakes
- Hole too shallow (insert sticks out, lid won't close)
- Hole too wide (insert spins, weak pull-out)
- Boss wall too thin (cracks during installation)
- No base fillet (stress crack at boss/wall junction)
- Angled installation (cross-threads screw)
