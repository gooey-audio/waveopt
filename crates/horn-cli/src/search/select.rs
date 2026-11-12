//! Pareto front and the shortlist by utility (ports of `common.pareto`,
//! `select_by_utility` and `enclosure_search.ends_for`).

/// A candidate: (id, family, objective to minimise, objective to maximise).
#[derive(Clone, Debug)]
pub struct Row {
    pub id: String,
    pub family: String,
    pub kmin: f64,
    pub kmax: f64,
}

/// Non-dominated flags for (minimise, maximise) points.
pub fn pareto(rows: &[Row]) -> Vec<bool> {
    rows.iter()
        .enumerate()
        .map(|(i, a)| !rows.iter().enumerate().any(|(j, b)| j != i && b.kmin <= a.kmin && b.kmax >= a.kmax && (b.kmin < a.kmin || b.kmax > a.kmax)))
        .collect()
}

/// Normalised kmax − normalised kmin over the rows.
pub fn utility(rows: &[Row]) -> Vec<f64> {
    let span = |f: &dyn Fn(&Row) -> f64| {
        let lo = rows.iter().map(f).fold(f64::INFINITY, f64::min);
        let hi = rows.iter().map(f).fold(f64::NEG_INFINITY, f64::max);
        (lo, (hi - lo).max(1e-9))
    };
    let (smin, sptp) = span(&|r| r.kmax);
    let (cmin, cptp) = span(&|r| r.kmin);
    rows.iter().map(|r| (r.kmax - smin) / sptp - (r.kmin - cmin) / cptp).collect()
}

/// Shortlist: Pareto members first, then by utility, at most
/// `max_per_family` per family and `n_select` in all. Returns
/// `(pareto flags, utilities, chosen indices ranked by utility)`.
pub fn select_by_utility(rows: &[Row], n_select: usize, max_per_family: usize) -> (Vec<bool>, Vec<f64>, Vec<usize>) {
    let front = pareto(rows);
    let util = utility(rows);
    let mut order: Vec<usize> = (0..rows.len()).collect();
    order.sort_by(|&a, &b| front[b].cmp(&front[a]).then(util[b].total_cmp(&util[a])).then(rows[a].id.cmp(&rows[b].id)));
    let mut chosen = Vec::new();
    let mut used: std::collections::BTreeMap<&str, usize> = Default::default();
    for i in order {
        let u = used.entry(rows[i].family.as_str()).or_default();
        if *u < max_per_family && chosen.len() < n_select {
            chosen.push(i);
            *u += 1;
        }
    }
    chosen.sort_by(|&a, &b| util[b].total_cmp(&util[a]).then(rows[a].id.cmp(&rows[b].id)));
    (front, util, chosen)
}

/// Ids of the `n` best rows (one family): Pareto first, then utility.
pub fn rank(rows: &[Row], n: usize) -> Vec<String> {
    select_by_utility(rows, n, n).2.into_iter().map(|i| rows[i].id.clone()).collect()
}

pub fn median(mut v: Vec<f64>) -> f64 {
    v.sort_by(f64::total_cmp);
    let n = v.len();
    if n == 0 {
        f64::NAN
    } else if n % 2 == 1 {
        v[n / 2]
    } else {
        0.5 * (v[n / 2 - 1] + v[n / 2])
    }
}

/// Start points of the two local-search runs of a family: `("min", id)`,
/// the least kmin among rows at or above the median kmax, and `("max",
/// id)`, the best kmax among rows at or below the median kmin (the
/// runner-up by summed ranks when both ends pick the same design).
pub fn ends(rows: &[Row]) -> Vec<(&'static str, String, String)> {
    if rows.is_empty() {
        return vec![];
    }
    let med_max = median(rows.iter().map(|r| r.kmax).collect());
    let med_min = median(rows.iter().map(|r| r.kmin).collect());
    let a = rows.iter().filter(|r| r.kmax >= med_max).min_by(|x, y| x.kmin.total_cmp(&y.kmin)).unwrap_or(&rows[0]);
    let b = rows.iter().filter(|r| r.kmin <= med_min).max_by(|x, y| x.kmax.total_cmp(&y.kmax)).unwrap_or(&rows[0]);
    let mut out = vec![("min", a.id.clone(), "least min-objective among designs at or above the family median max-objective".to_string())];
    if b.id != a.id {
        out.push(("max", b.id.clone(), "best max-objective among designs at or below the family median min-objective".into()));
    } else {
        let rank_of = |key: &dyn Fn(&Row) -> f64| -> Vec<usize> {
            let mut idx: Vec<usize> = (0..rows.len()).collect();
            idx.sort_by(|&i, &j| key(&rows[i]).total_cmp(&key(&rows[j])));
            let mut r = vec![0; rows.len()];
            for (k, i) in idx.into_iter().enumerate() {
                r[i] = k;
            }
            r
        };
        let (rmax, rmin) = (rank_of(&|r| -r.kmax), rank_of(&|r| r.kmin));
        let mut order: Vec<usize> = (0..rows.len()).collect();
        order.sort_by_key(|&i| (rmax[i] + rmin[i], i));
        if let Some(&j) = order.iter().find(|&&j| rows[j].id != a.id) {
            out.push(("max", rows[j].id.clone(), "runner-up by summed ranks (both ends picked the same design)".into()));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(id: &str, fam: &str, kmin: f64, kmax: f64) -> Row {
        Row { id: id.into(), family: fam.into(), kmin, kmax }
    }

    #[test]
    fn pareto_and_selection_on_a_hand_made_set() {
        let rows = vec![
            row("a", "F", 1.0, 60.0), // front
            row("b", "F", 2.0, 70.0), // front
            row("c", "F", 3.0, 65.0), // dominated by b
            row("d", "G", 1.5, 50.0), // dominated by a
            row("e", "G", 4.0, 80.0), // front
        ];
        assert_eq!(pareto(&rows), [true, true, false, false, true]);
        let (_, util, chosen) = select_by_utility(&rows, 3, 1);
        // One per family: the best front member of F, then of G.
        let ids: Vec<&str> = chosen.iter().map(|&i| rows[i].id.as_str()).collect();
        assert_eq!(ids.len(), 2);
        assert!(ids.contains(&"e"));
        assert!(ids.contains(&"b") || ids.contains(&"a"));
        assert!(util[1] > util[2]);
        assert_eq!(rank(&rows, 3).len(), 3);
    }

    #[test]
    fn ends_pick_both_sides() {
        let rows = vec![row("a", "F", 1.0, 60.0), row("b", "F", 2.0, 70.0), row("c", "F", 3.0, 80.0), row("d", "F", 1.2, 55.0)];
        let e = ends(&rows);
        assert_eq!(e.len(), 2);
        assert_eq!(e[0].1, "b");
        // Best kmax among kmin <= median 1.6: a (60) over d (55).
        assert_eq!(e[1].1, "a");
    }
}
