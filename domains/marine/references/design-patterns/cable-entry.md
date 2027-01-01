# Cable Entry Design Pattern

## Cable Gland Boss
- Thread: PG or Metric (see cable-glands.json)
- Boss height = 2x thread pitch minimum engagement
- Boss OD = gland hex + 4mm (for wall thickness)
- Drill hole = gland thread OD (from cable-glands.json)
- Chamfer entry: 0.5mm at 45 degrees

## Common Sizes for Marine Electronics
| Application | Cable OD (mm) | Gland Size | Drill Hole |
|-------------|---------------|------------|------------|
| Sensor wire | 3-5           | PG7 / M12  | 12.5 / 12  |
| NMEA 2000   | 6-8           | PG9 / M16  | 15.2 / 16  |
| Shore power | 10-14         | PG16 / M25 | 22.5 / 25  |
| Multi-cable | 15-21         | PG25 / M32 | 33.0 / 32  |

## Strain Relief
- Internal cable tie mount 20mm from gland entry
- Drip loop: cable should curve down below entry point
- Never pull cables tight through glands

## Direct Molded Cable Entry (no gland)
- For permanent installations
- Hole = cable OD + 0.5mm
- Fill with marine silicone sealant
- Not removable / not serviceable

## Print Considerations
- Thread boss: print vertically (thread along Z)
- M/PG threads are too fine for FDM — use commercial glands
- Print the hole, thread the gland in (self-tapping into ASA works for PG7/PG9)
- For larger sizes: heat-set threaded inserts or print tap-ready holes

## Waterproofing Chain
1. Cable gland seals cable-to-housing
2. Gasket seals lid-to-body
3. Sealant on any panel-mount connectors
4. Drip loops prevent water tracking along cables
