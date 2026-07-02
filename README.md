# Horn Optimizer — Parametric Waveguide Optimization with BEM++

An open-source experimental toolchain that generates horn/waveguide geometries from
Rust-defined CAD parameters, evaluates their acoustic behavior with BEM++/Helmholtz
solvers, and iteratively optimizes the shape for target frequency response, directivity,
and manufacturability.

## Quick Start

```bash
# Build
cargo build --release

# Generate a mesh
cargo run -- generate examples/axisymmetric_round_waveguide.toml -o output.stl

# Run a simulation (requires Python3 + numpy)
cargo run -- simulate examples/axisymmetric_round_waveguide.toml

# Run optimization
cargo run -- optimize examples/optimize_beamwidth.toml -o outputs/

# Show system info
cargo run -- info
```

## Architecture

```
Rust parametric CAD model
        ↓
Generate horn/waveguide surface mesh
        ↓
Export mesh: STL/OBJ
        ↓
Python bridge / solver runner
        ↓
BEM++ Helmholtz acoustic solve (or analytical fallback)
        ↓
Sample pressure field on listening sphere/grid
        ↓
Compute acoustic metrics
        ↓
Optimizer proposes new geometry parameters
        ↓
Repeat
        ↓
Export best design for printing/testing
```

## Crate Structure

| Crate | Purpose |
|-------|---------|
| `horn-geometry` | Parametric horn generation (axisymmetric, rectangular, spline) |
| `horn-mesh` | Mesh export (STL, OBJ) and quality analysis |
| `horn-optimize` | Optimization engine, Python solver bridge, metrics |
| `horn-cli` | CLI interface |

## Supported Features

### Horn Types
- Axisymmetric (revolved 2D profile)
- Rectangular waveguide
- Spline-defined (planned)

### Flare Profiles
- Conical, Exponential, Hyperbolic
- Tractrix, Le Cléac'h, OS Waveguide

### Optimization Methods
- Nelder-Mead simplex
- Random search
- Particle swarm optimization
- Bayesian optimization (planned)

### Simulation Backends
- **BEM++** (recommended): Full boundary element method for Helmholtz exterior
- **Analytical piston-in-baffle**: Fast fallback using classical acoustics

## Dependencies

### Required
- Rust 1.74+
- Python 3.8+

### Recommended (for production use)
- `pip install bempp-cl numpy scipy trimesh`
- CUDA toolkit (for GPU-accelerated BEM solvers)

### Fallback (zero-dependency mode)
The Python solver falls back to a pure stdlib analytical model if no packages
are installed.

## Example Configurations

See the `examples/` directory:
- `axisymmetric_round_waveguide.toml` — 1" exponential horn
- `rectangular_90x60_waveguide.toml` — 90°×60° OS waveguide
- `optimize_beamwidth.toml` — Optimization problem definition

## License

MIT
