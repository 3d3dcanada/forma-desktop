// Grams per cubic centimetre of a solid part, for the weight in the inspector.
export const MATERIALS: Array<{ name: string; density: number }> = [
  { name: "PLA", density: 1.24 }, { name: "PETG", density: 1.27 }, { name: "ABS", density: 1.04 }, { name: "ASA", density: 1.07 }, { name: "TPU", density: 1.21 }, { name: "Nylon", density: 1.14 }, { name: "Polycarbonate", density: 1.2 },
  { name: "Aluminium 6061", density: 2.7 }, { name: "Steel", density: 7.85 }, { name: "Stainless steel 316", density: 8.0 }, { name: "Brass", density: 8.5 }, { name: "Titanium", density: 4.43 }, { name: "Plywood", density: 0.6 },
];
/** Instead of a volume or a weight. */
export const OPEN = "Not closed";
const densityOf = (name: string) => MATERIALS.find((material) => material.name === name)?.density ?? MATERIALS[0].density;
export const weight = (mm3: number | null, material: string) => {
  if (mm3 === null) return OPEN;
  const grams = (mm3 / 1000) * densityOf(material);
  return grams >= 1000 ? `${(grams / 1000).toFixed(2)} kg` : `${grams < 10 ? grams.toFixed(2) : grams.toFixed(1)} g`;
};
