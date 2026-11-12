// Size limit for the in-browser structural solve (one wasm worker, single
// threaded). Mirrors `horn_fem::dof_estimate`: 3 DOFs per node, (n+1)² nodes
// per wall or shelf. At the 18-division maximum the eigen solve dominates.

export const FEM_DOF_BUDGET = 12_000;

export function femDofs(structure: any): number {
  const n = (structure?.divisions ?? 10) + 1;
  return 3 * (6 + (structure?.shelves?.length ?? 0)) * n * n;
}

/** Rough browser time (s) for the whole run: eigen ~ DOF^1.5, plus the sweep. */
export function femSeconds(structure: any): number {
  const dofs = femDofs(structure);
  const variants = (structure?.braces?.length || structure?.shelves?.length) && structure?.compare_unbraced !== false ? 2 : 1;
  const modes = structure?.modes ?? 64;
  return variants * (2e-6 * dofs ** 1.5 * (modes / 64) + 0.004 * (structure?.n_freqs ?? 64));
}
