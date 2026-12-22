/* Attribute vocabulary for the who-says-what table: the graph's attribute codes and API units
   (api/queries.py ATTRIBUTES) rendered as reader-facing names. Unknown codes and units fall
   through unchanged, so a new attribute never renders blank. */

const LABELS: Record<string, string> = {
  disposition: "Disposition",
  period_days: "Orbital period",
  planet_radius_re: "Planet radius",
  planet_mass_me: "Planet mass",
  semi_major_axis_au: "Orbit size",
  depth_ppm: "Transit depth",
  duration_hr: "Transit duration",
  epoch_bjd: "Transit epoch",
  teff_k: "Host Teff",
  rstar_rsun: "Host radius",
  mstar_msun: "Host mass",
  logg: "Host log g",
  parallax_mas: "Parallax",
  distance_pc: "Distance",
  tmag: "TESS magnitude",
  vmag: "V magnitude",
};

const UNITS: Record<string, string> = {
  R_earth: "R⊕",
  M_earth: "M⊕",
  R_sun: "R☉",
  M_sun: "M☉",
  "log10(cm/s^2)": "log10(cm/s²)",
  // the KV strip and every period column say "(d)"; the claims table says the same
  days: "d",
};

export function attributeLabel(attribute: string): string {
  return LABELS[attribute] ?? attribute;
}

export function unitLabel(unit: string | null | undefined): string | null {
  if (!unit) return null;
  return UNITS[unit] ?? unit;
}

const UNIT_WORDS: Record<string, string> = {
  R_earth: "Earth radii",
  M_earth: "Earth masses",
  R_sun: "solar radii",
  M_sun: "solar masses",
  hr: "hours",
  pc: "parsecs",
  "log10(cm/s^2)": "",
  mag: "",
  BJD: "",
};

/** A unit as a sentence says it, with the space before it: " Earth radii", and nothing for a
    quantity whose name already says it (a magnitude, log g). For names read aloud, where the
    symbol of unitLabel would be spelled out. */
export function unitWords(unit: string | null | undefined): string {
  const words = unit ? (UNIT_WORDS[unit] ?? unit) : "";
  return words ? ` ${words}` : "";
}
