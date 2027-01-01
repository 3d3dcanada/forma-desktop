# Gasket Groove Design Pattern

## Rectangular Groove (standard for FDM)
- Width = cord_diameter * 1.2 (static) or * 1.05 (dynamic)
- Depth = cord_diameter * (1 - compression_ratio)
- Bottom corner radius: 0.3mm minimum
- No draft angle (straight walls)

## Compression Ratios
- Static seal (IP65): 15-25%
- Static seal (IP67): 20-30%
- Static seal (IP68): 25-35%
- Dynamic seal: 10-20%

## Fill Ratio
- groove_fill = (cord_cross_section / groove_cross_section) * 100
- Static: max 75% fill
- Dynamic: max 85% fill
- Under-fill causes leakage, over-fill causes lid bulge

## Common Cord Diameters for Marine
| Application | Cord Dia (mm) | Groove Width (mm) | Groove Depth (mm) |
|-------------|---------------|--------------------|--------------------|
| Small box   | 1.78          | 2.14               | 1.34               |
| Medium box  | 2.62          | 3.14               | 1.97               |
| Large box   | 3.53          | 4.24               | 2.65               |
| Panel seal  | 5.33          | 6.40               | 4.00               |

## FDM Groove Quality
- Minimum groove width: 1.5mm (below this, nozzle can't resolve)
- Print groove facing up or facing build plate
- Never print groove on sidewall (layer lines cross groove)
- 0.1mm layer height for groove surfaces when possible
- Sand groove bottom with 400 grit for better seal

## O-Ring vs Printed TPU Gasket
- O-ring: tighter tolerances, better seal, standard sizes
- TPU gasket: any shape, cheaper, custom profiles
- For IP67+: prefer commercial O-ring in printed groove
- For IP65: printed TPU gasket is sufficient
