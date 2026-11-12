// Lumped-element enclosure model response (horn-lem `LemResponse`).

export interface LemDerived {
  fs: number;
  qts: number;
  qes: number;
  qms: number;
  vas: number;
  bl: number;
  mms: number;
  mmd: number;
  cms: number;
  rms: number;
  ebp: number;
  vb_eff: number;
  alpha: number;
  fc: number | null;
  qtc: number | null;
  fb: number | null;
  fp: number | null;
  port_length: number | null;
  sp: number | null;
  f3: number | null;
  f6: number | null;
  f10: number | null;
  eta0_pct: number;
  sensitivity_1w_db: number;
  sensitivity_2v83_db: number;
  sensitivity_db: number;
  spl_passband_db: number;
  excursion_peak_mm: number;
  port_velocity_peak_ms: number | null;
  z_min: number;
  z_min_freq: number;
  max_spl_passband_db: number;
  alignment_hint: string;
  /** Number of driver slots and their total cone area (cm²). */
  n_drivers: number;
  sd_total_cm2: number;
}

export interface DriverSi {
  re: number;
  le: number;
  fs: number;
  qms: number;
  qes: number;
  qts: number;
  vas: number;
  bl: number;
  mms: number;
  mmd: number;
  cms: number;
  rms: number;
  sd: number;
  a: number;
  xmax: number;
  pe: number;
  ebp: number;
  eta0: number;
}

/** Complex value [re, im]. */
export type Complex = [number, number];

/** Response of one driver slot (horn-lem `DriverResponse`). */
export interface LemDriverResponse {
  /** SPL of this cone alone (lumped monopole). */
  spl: number[];
  excursion_mm: number[];
  /** Amplifier current of the slot (A) and power into the driver (W). */
  current_a: number[];
  power_w: number[];
  /** Complex rms cone volume velocity (m³/s). */
  ud: Complex[];
}

export interface LemResponse {
  freqs: number[];
  spl: number[];
  spl_cone: number[];
  spl_port: number[];
  phase_deg: number[];
  group_delay_ms: number[];
  z_mag: number[];
  z_phase_deg: number[];
  /** Largest cone excursion over the drivers. */
  excursion_mm: number[];
  pr_excursion_mm: number[] | null;
  port_velocity_ms: number[] | null;
  current_a: number[];
  power_w: number[];
  max_spl: (number | null)[];
  max_spl_limit: string[];
  spl_bem: (number | null)[] | null;
  baffle_step_db: (number | null)[] | null;
  /** Complex lumped far-field pressure (Pa) and BEM on-axis pressure. */
  p_complex: Complex[];
  p_bem: (Complex | null)[] | null;
  /** Per driver slot, in slot order. */
  drivers: LemDriverResponse[];
  radiation: "lumped" | "piston" | "tabulated";
  derived: LemDerived;
  /** Slot 0's driver; every slot's in `drivers_si`. */
  driver_si: DriverSi;
  drivers_si: DriverSi[];
  warnings: string[];
  notes: string[];
}
