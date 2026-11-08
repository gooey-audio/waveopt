// Size limit for the in-browser structural solve (one wasm worker, single
// threaded). Mirrors `horn_fem::dof_estimate`: 3 DOFs per node, (n+1)² nodes
// per wall or shelf. At the 18-division maximum the eigen solve dominates.
// Defaults follow `horn_fem::Settings::default()` (divisions 16, modes 64,
// 64 frequencies, unbraced comparison on).

export const FEM_DOF_BUDGET = 12_000;

export function femDofs(structure: any): number {
  const n = (structure?.divisions ?? 16) + 1;
  return 3 * (6 + (structure?.shelves?.length ?? 0)) * n * n;
}

/** Variants a run solves: the braced cabinet, plus the unbraced one when there are braces to compare. */
export function femVariants(structure: any): number {
  return (structure?.braces?.length || structure?.shelves?.length) && structure?.compare_unbraced !== false ? 2 : 1;
}

/**
 * Rough browser time (s) for the whole run: eigen ~ DOF^1.5, plus the sweep.
 * Driver slots and ports add openings, not DOFs, so they do not change it.
 */
export function femSeconds(structure: any): number {
  const dofs = femDofs(structure);
  const modes = structure?.modes ?? 64;
  return femVariants(structure) * (2e-6 * dofs ** 1.5 * (modes / 64) + 0.004 * (structure?.n_freqs ?? 64));
}
