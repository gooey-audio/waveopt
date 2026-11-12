//! Seeded Latin hypercube sampling (SplitMix64, so a seed gives the same
//! points on every platform and build).

/// SplitMix64 (Steele, Lea, Flood 2014).
#[derive(Clone, Debug)]
pub struct Rng(u64);

impl Rng {
    pub fn new(seed: u64) -> Self {
        Rng(seed)
    }
    pub fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E3779B97F4A7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
        z ^ (z >> 31)
    }
    /// Uniform in [0, 1).
    pub fn f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / (1u64 << 53) as f64
    }
    /// Uniform in 0..n.
    pub fn below(&mut self, n: usize) -> usize {
        (self.f64() * n as f64) as usize % n.max(1)
    }
    /// Fisher–Yates shuffle.
    pub fn shuffle<T>(&mut self, v: &mut [T]) {
        for i in (1..v.len()).rev() {
            let j = self.below(i + 1);
            v.swap(i, j);
        }
    }
}

/// FNV-1a (64 bit): stable hashes for seeds and cache keys.
pub fn fnv(text: &str) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in text.bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

/// One Latin hypercube batch: `n` points in `[0, 1)^dims`, each dimension
/// split into n strata with exactly one point in each.
pub fn lhs(rng: &mut Rng, n: usize, dims: usize) -> Vec<Vec<f64>> {
    let mut pts = vec![vec![0.0; dims]; n];
    for j in 0..dims {
        let mut perm: Vec<usize> = (0..n).collect();
        rng.shuffle(&mut perm);
        for (i, p) in pts.iter_mut().enumerate() {
            p[j] = (perm[i] as f64 + rng.f64()) / n as f64;
        }
    }
    pts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn same_seed_same_points() {
        let a = lhs(&mut Rng::new(7), 10, 3);
        let b = lhs(&mut Rng::new(7), 10, 3);
        assert_eq!(a, b);
        assert_ne!(a, lhs(&mut Rng::new(8), 10, 3));
    }

    #[test]
    fn one_point_per_stratum() {
        let n = 16;
        let pts = lhs(&mut Rng::new(1), n, 4);
        for j in 0..4 {
            let mut bins: Vec<usize> = pts.iter().map(|p| (p[j] * n as f64) as usize).collect();
            bins.sort();
            assert_eq!(bins, (0..n).collect::<Vec<_>>());
        }
    }
}
