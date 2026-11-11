//! `box search`: a resumable enclosure search from a TOML spec, Rust only
//! (plan H5). Stages, each idempotent, results under `--out`:
//!
//! 1. `sample`: seeded Latin hypercube per family until `n_valid` designs
//!    pass sync, validation, fit and the spec's rules (`sample.json`).
//! 2. `screen`: lumped model plus score of every valid design (`screen.json`).
//! 3. `bem`: the best `n_bem` per family at the screen tier (`bem/<id>.json`).
//! 4. `local`: two coordinate searches per family on the BEM objectives
//!    (`local/<family>-<min|max>.json`; their steps in `bem/`).
//! 5. `rescore`: the start and best of every run at the rescore tier
//!    (`rescore/<id>.json` and the full `box bem` result `<id>.full.json`).
//! 6. `select`: Pareto plus utility with a per-family cap (`select.json`).
//! 7. `export`: `export/<rank>-<id>/{design.json, cabinet.stl, summary.md}`
//!    and `summary.md`.
//!
//! `--shard i/n` computes every n-th item of the BEM stages; the other
//! shards' files are picked up from `--out` when the run is repeated.

mod export;
mod local;
mod sample;
mod select;
pub mod spec;

use std::collections::BTreeMap;
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::time::Instant;

use anyhow::{bail, Context as _, Result};
use horn_geometry::enclosure::EnclosureDesign;
use horn_lem::Load;
use rayon::prelude::*;
use serde_json::{json, Value};

use sample::{fnv, Rng};
use spec::{build_design, reason_key, unit_values, Family, Spec};

pub const STAGES: [&str; 7] = ["sample", "screen", "bem", "local", "rescore", "select", "export"];

#[derive(clap::Args, Clone, Debug)]
pub struct SearchArgs {
    /// Spec TOML (e.g. specs/ehr1.toml)
    pub spec: String,
    /// Output directory (default runs/search/<id>, or <id>-dry with --dry-run)
    #[arg(long)]
    pub out: Option<String>,
    /// Stop after this stage: sample, screen, bem, local, rescore, select, export
    #[arg(long, default_value = "export")]
    pub until: String,
    /// Compute every n-th item of the BEM stages (`i/n`); repeat the run
    /// once the other shards' files are in --out
    #[arg(long)]
    pub shard: Option<String>,
    /// Compute no BEM: every result must already be in --out (from the
    /// shards); then select and export
    #[arg(long)]
    pub merge: bool,
    /// Lumped model with a piston load in place of the BEM (tests, CI)
    #[arg(long)]
    pub dry_run: bool,
    /// Time one lumped solve and one BEM run per tier, estimate the search
    #[arg(long)]
    pub bench: bool,
    /// Only these families (comma list of ids)
    #[arg(long)]
    pub families: Option<String>,
    /// Worker threads (default: all cores)
    #[arg(long, short = 'j')]
    pub threads: Option<usize>,
    #[arg(long)]
    pub n_valid: Option<usize>,
    #[arg(long)]
    pub n_bem: Option<usize>,
    #[arg(long)]
    pub local_budget: Option<usize>,
    #[arg(long)]
    pub n_select: Option<usize>,
    /// Override the spec's screen tier (bem and local stages)
    #[arg(long)]
    pub screen_tier: Option<String>,
    /// Override the spec's rescore tier
    #[arg(long)]
    pub rescore_tier: Option<String>,
    /// Matrix precision: f32 or f64
    #[arg(long, default_value = "f32")]
    pub precision: String,
    /// Frequencies solved at once per BEM run (default: auto)
    #[arg(long)]
    pub concurrency: Option<usize>,
    /// Memory budget for the matrices in flight, GB (default: 60 % of RAM)
    #[arg(long)]
    pub max_memory_gb: Option<f64>,
    /// Keep the full `box bem` result of every BEM stage design (rescore always keeps it)
    #[arg(long)]
    pub keep_full: bool,
    /// NDJSON progress events on stderr instead of human lines
    #[arg(long)]
    pub progress: bool,
    /// No progress on stderr
    #[arg(long, short = 'q')]
    pub quiet: bool,
}

/// Progress on stderr: human lines or NDJSON events.
pub(crate) struct Log {
    ndjson: bool,
    quiet: bool,
    t0: Instant,
}

impl Log {
    fn event(&self, v: Value, human: impl FnOnce() -> String) {
        let err = std::io::stderr();
        let mut e = err.lock();
        if self.ndjson {
            let mut v = v;
            if let Value::Object(m) = &mut v {
                m.insert("t".into(), json!((self.t0.elapsed().as_secs_f64() * 10.0).round() / 10.0));
            }
            let _ = serde_json::to_writer(&mut e, &v);
            let _ = e.write_all(b"\n");
        } else if !self.quiet {
            let _ = writeln!(e, "{}", human());
        }
    }
}

pub(crate) struct Ctx {
    pub spec: Spec,
    pub spec_text: String,
    pub base: Value,
    pub out: PathBuf,
    pub fams: Vec<Family>,
    pub kmin: String,
    pub kmax: String,
    pub budget: spec::Budget,
    pub screen_tier: String,
    pub rescore_tier: String,
    pub dry: bool,
    pub precision: horn_bem::Precision,
    pub scorer: horn_score::Scorer,
    pub target: horn_score::Target,
    pub concurrency: Option<usize>,
    pub max_memory_bytes: Option<usize>,
    pub keep_full: bool,
    pub shard: Option<(usize, usize)>,
    pub merge: bool,
    pub log: Log,
}

/// A design to evaluate.
#[derive(Clone)]
struct Item {
    id: String,
    family: String,
    origin: String,
    unit: Vec<f64>,
    design: EnclosureDesign,
}

impl Ctx {
    fn path(&self, rel: &str) -> PathBuf {
        self.out.join(rel)
    }

    fn tier_label(&self, tier: &str) -> String {
        if self.dry {
            format!("dry-run({tier})")
        } else {
            tier.to_string()
        }
    }

    /// Cache key of a record: the design, tier, precision, target and scorer.
    fn record_key(&self, d: &EnclosureDesign, tier: &str) -> String {
        let text = format!(
            "{}|{}|{:?}|{}|{}|{}",
            serde_json::to_string(d).unwrap_or_default(),
            self.tier_label(tier),
            self.precision,
            serde_json::to_string(&self.target).unwrap_or_default(),
            self.scorer.as_str(),
            self.kmin.clone() + "/" + &self.kmax
        );
        format!("{:016x}", fnv(&text))
    }

    fn owns(&self, k: usize) -> bool {
        !self.merge && self.shard.is_none_or(|(i, n)| k % n == i)
    }
}

fn read_json(path: &Path) -> Option<Value> {
    serde_json::from_slice(&std::fs::read(path).ok()?).ok()
}

/// Write JSON through a temporary file and a rename, so a concurrent
/// reader (another shard on a shared disk) never sees half a file.
fn write_json(path: &Path, v: &Value) -> Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension(format!("tmp{}", std::process::id()));
    std::fs::write(&tmp, serde_json::to_vec(v)?).with_context(|| format!("writing {}", tmp.display()))?;
    std::fs::rename(&tmp, path).with_context(|| format!("writing {}", path.display()))?;
    Ok(())
}

fn num(v: &Value) -> f64 {
    v.as_f64().unwrap_or(f64::NAN)
}

fn fmt_s(s: f64) -> String {
    if s < 60.0 {
        format!("{s:.1} s")
    } else if s < 3600.0 {
        format!("{}m{:02}s", (s / 60.0) as u64, (s % 60.0) as u64)
    } else {
        format!("{}h{:02}m", (s / 3600.0) as u64, ((s % 3600.0) / 60.0) as u64)
    }
}

/// An objective from a score JSON: `score`, or a field of `figures` or `subscores`.
fn metric(score: &Value, key: &str) -> f64 {
    if key == "score" {
        return num(&score["score"]);
    }
    let f = num(&score["figures"][key]);
    if f.is_finite() {
        f
    } else {
        num(&score["subscores"][key])
    }
}

/// The score JSON without its curves.
fn slim_score(score: &Value) -> Value {
    let mut s = score.clone();
    if let Value::Object(m) = &mut s {
        m.remove("curves");
        if let Some(Value::Object(sc)) = m.get_mut("scores") {
            for v in sc.values_mut() {
                if let Value::Object(x) = v {
                    x.remove("curves");
                }
            }
        }
    }
    s
}

const DERIVED_KEYS: [&str; 14] =
    ["vb_eff", "fb", "fc", "qtc", "f3", "f6", "f10", "port_length", "port_velocity_peak_ms", "excursion_peak_mm", "max_spl_passband_db", "sensitivity_db", "z_min", "alignment_hint"];
const BEM_KEYS: [&str; 7] = ["baffle_step_db", "baffle_step_hz", "f3_bem", "di_1k_db", "max_spl_bem_db", "reciprocity_max_rel", "bass_level_4pi_db"];

fn pick(v: &Value, keys: &[&str]) -> Value {
    Value::Object(keys.iter().filter_map(|k| v.get(*k).map(|x| ((*k).to_string(), x.clone()))).collect())
}

/// Evaluate a design: lumped (`tier` None), or the BEM at `tier` (the
/// lumped model with a piston load in a dry run). Returns the record and,
/// for a BEM run, the full `box bem` result.
fn evaluate(ctx: &Ctx, item: &Item, tier: Option<&str>) -> (Value, Option<Value>) {
    let t = Instant::now();
    let d = &item.design;
    let res: Result<(Value, Value, Value, Option<Value>)> = (|| {
        let lumped = |load: Load| -> Result<(Value, Value, Value, Option<Value>)> {
            let lem = horn_lem::solve(d, load).map_err(|e| anyhow::anyhow!("lumped model: {e}"))?;
            let sc = horn_score::score(&horn_score::Context::from_lem(&lem, d, None, ctx.target.clone()), ctx.scorer).map_err(|e| anyhow::anyhow!("scoring: {e}"))?;
            Ok((sc, json!({}), serde_json::to_value(&lem.derived)?, None))
        };
        match tier {
            None => lumped(Load::Lumped),
            Some(_) if ctx.dry => lumped(Load::Piston2pi),
            Some(tier) => {
                let opts = crate::cabinet_bem::Options {
                    tier: crate::cabinet_bem::tier(tier)?,
                    precision: ctx.precision,
                    scorer: ctx.scorer,
                    target: ctx.target.clone(),
                    concurrency: ctx.concurrency,
                    max_memory_bytes: ctx.max_memory_bytes,
                };
                let out = crate::cabinet_bem::run(d, &opts, &crate::cabinet_bem::Progress::new(false, true))?;
                Ok((out["score"].clone(), out["figures"].clone(), out["lem"]["derived"].clone(), Some(out)))
            }
        }
    })();
    let tier_label = tier.map_or("lumped".to_string(), |t| ctx.tier_label(t));
    let mut rec = json!({
        "id": item.id, "family": item.family, "origin": item.origin, "tier": tier_label,
        "key": ctx.record_key(d, tier.unwrap_or("lumped")), "unit": item.unit,
    });
    let m = rec.as_object_mut().expect("object");
    let mut full = None;
    match res {
        Ok((score, figs, derived, out)) => {
            let (a, b) = (metric(&score, &ctx.kmin), metric(&score, &ctx.kmax));
            if !(a.is_finite() && b.is_finite()) {
                m.insert("error".into(), json!(format!("unscored: {} or {} is missing ({})", ctx.kmin, ctx.kmax, score["notes_bad"])));
            }
            m.insert("objectives".into(), json!({ ctx.kmin.as_str(): a, ctx.kmax.as_str(): b }));
            m.insert("score".into(), score["score"].clone());
            m.insert("verdict".into(), score["verdict"].clone());
            m.insert("scores".into(), slim_score(&score)["scores"].clone());
            m.insert("figures".into(), score["figures"].clone());
            m.insert("bem".into(), pick(&figs, &BEM_KEYS));
            m.insert("derived".into(), pick(&derived, &DERIVED_KEYS));
            m.insert("notes_bad".into(), score["notes_bad"].clone());
            full = out;
        }
        Err(e) => {
            m.insert("error".into(), json!(format!("{e:#}")));
        }
    }
    m.insert("seconds".into(), json!((t.elapsed().as_secs_f64() * 100.0).round() / 100.0));
    if tier.is_some() {
        m.insert("design".into(), serde_json::to_value(d).unwrap_or(Value::Null));
    }
    (rec, full)
}

fn objectives(ctx: &Ctx, rec: &Value) -> (f64, f64) {
    (num(&rec["objectives"][&ctx.kmin]), num(&rec["objectives"][&ctx.kmax]))
}

fn ok(rec: &Value) -> bool {
    rec.get("error").is_none() && rec.get("objectives").is_some()
}

/// The cached record of `item` in `dir` (when its key matches), computed
/// and written when `compute` is set.
fn cached(ctx: &Ctx, dir: &str, item: &Item, tier: &str, compute: bool, keep_full: bool) -> Result<Option<Value>> {
    let path = ctx.path(&format!("{dir}/{}.json", item.id));
    let key = ctx.record_key(&item.design, tier);
    if let Some(r) = read_json(&path) {
        if r["key"] == json!(key) {
            return Ok(Some(r));
        }
    }
    if !compute {
        return Ok(None);
    }
    let (rec, full) = evaluate(ctx, item, Some(tier));
    write_json(&path, &rec)?;
    if let (Some(full), true) = (full, keep_full) {
        write_json(&ctx.path(&format!("{dir}/{}.full.json", item.id)), &full)?;
    }
    Ok(Some(rec))
}

fn row_of(ctx: &Ctx, rec: &Value) -> select::Row {
    let (a, b) = objectives(ctx, rec);
    select::Row { id: rec["id"].as_str().unwrap_or("").into(), family: rec["family"].as_str().unwrap_or("").into(), kmin: a, kmax: b }
}

/// Evaluate a list of items at `tier` into `dir`: this shard's items are
/// computed, the rest read. Returns the records by id and how many are missing.
fn run_items(ctx: &Ctx, stage: &str, dir: &str, items: &[Item], tier: &str, keep_full: bool) -> Result<(BTreeMap<String, Value>, usize)> {
    let mut recs = BTreeMap::new();
    let mut missing = 0;
    let t0 = Instant::now();
    let mine = items.iter().enumerate().filter(|(k, _)| ctx.owns(*k)).count();
    let mut done = 0;
    for (k, it) in items.iter().enumerate() {
        let compute = ctx.owns(k);
        let had = read_json(&ctx.path(&format!("{dir}/{}.json", it.id))).is_some_and(|r| r["key"] == json!(ctx.record_key(&it.design, tier)));
        match cached(ctx, dir, it, tier, compute, keep_full)? {
            Some(r) => {
                if compute && !had {
                    done += 1;
                    let el = t0.elapsed().as_secs_f64();
                    let eta = el / done as f64 * (mine - done) as f64;
                    log_rec(ctx, stage, &format!("{}/{}", k + 1, items.len()), &r, Some(eta));
                }
                recs.insert(it.id.clone(), r);
            }
            None => missing += 1,
        }
    }
    Ok((recs, missing))
}

fn log_rec(ctx: &Ctx, stage: &str, pos: &str, r: &Value, eta: Option<f64>) {
    let (a, b) = objectives(ctx, r);
    ctx.log.event(json!({"type": "design", "stage": stage, "pos": pos, "id": r["id"], "objectives": r["objectives"], "verdict": r["verdict"], "error": r["error"], "seconds": r["seconds"], "eta_s": eta}), || {
        let tail = eta.map_or(String::new(), |e| format!("  eta {}", fmt_s(e)));
        match r["error"].as_str() {
            Some(e) => format!("[{stage} {pos}] {}  error: {e}", r["id"].as_str().unwrap_or("?")),
            None => format!(
                "[{stage} {pos}] {}  {} {a:.2}  {} {b:.1} ({})  {}{tail}",
                r["id"].as_str().unwrap_or("?"),
                ctx.kmin,
                ctx.kmax,
                r["verdict"].as_str().unwrap_or("?"),
                fmt_s(num(&r["seconds"]))
            ),
        }
    });
}

/// Stop at a shard barrier: other shards' results are not in --out yet.
fn waiting(ctx: &Ctx, stage: &str, have: usize, total: usize) -> Result<()> {
    if ctx.merge {
        bail!("--merge: {} of {total} {stage} results are missing from {}; copy every shard's {stage}/ files there first", total - have, ctx.out.display());
    }
    let (i, n) = ctx.shard.unwrap_or((0, 1));
    ctx.log.event(json!({"type": "waiting", "stage": stage, "have": have, "total": total, "shard": [i, n]}), || {
        format!(
            "{stage}: shard {i}/{n} done; {have} of {total} results in {}. Copy the other shards' files into it and run the same command again (it resumes), or `--merge` at the end.",
            ctx.out.display()
        )
    });
    Ok(())
}

pub fn run(args: SearchArgs) -> Result<()> {
    if let Some(n) = args.threads {
        rayon::ThreadPoolBuilder::new().num_threads(n).build_global().context("configuring the thread pool")?;
    }
    let until = STAGES.iter().position(|s| *s == args.until).with_context(|| format!("--until must be one of {}", STAGES.join(", ")))?;
    let (spec, spec_text) = Spec::load(&args.spec)?;
    let fams: Vec<Family> = match &args.families {
        None => spec.families.clone(),
        Some(list) => list.split(',').map(|f| spec.family(f.trim()).cloned()).collect::<Result<_>>()?,
    };
    let (kmin, kmax) = spec.keys()?;
    let mut budget = spec.budget.clone();
    budget.n_valid = args.n_valid.unwrap_or(budget.n_valid);
    budget.n_bem = args.n_bem.unwrap_or(budget.n_bem);
    budget.local_budget = args.local_budget.unwrap_or(budget.local_budget);
    budget.n_select = args.n_select.unwrap_or(budget.n_select);
    let screen_tier = args.screen_tier.clone().unwrap_or_else(|| spec.tiers.screen.clone());
    let rescore_tier = args.rescore_tier.clone().unwrap_or_else(|| spec.tiers.rescore.clone());
    for t in [&screen_tier, &rescore_tier] {
        crate::cabinet_bem::tier(t)?;
    }
    let out = PathBuf::from(args.out.clone().unwrap_or_else(|| format!("runs/search/{}{}", spec.id, if args.dry_run { "-dry" } else { "" })));
    std::fs::create_dir_all(&out).with_context(|| format!("creating {}", out.display()))?;
    let base = spec.base_json()?;
    let ctx = Ctx {
        scorer: spec.scorer.parse().map_err(|e: String| anyhow::anyhow!(e))?,
        target: spec.build.target.clone(),
        spec_text,
        base,
        out,
        fams,
        kmin,
        kmax,
        budget,
        screen_tier,
        rescore_tier,
        dry: args.dry_run,
        precision: match args.precision.as_str() {
            "f32" => horn_bem::Precision::F32,
            "f64" => horn_bem::Precision::F64,
            _ => bail!("precision must be f32 or f64"),
        },
        concurrency: args.concurrency,
        max_memory_bytes: args.max_memory_gb.filter(|g| g.is_finite() && *g > 0.0).map(|g| (g * 1e9) as usize),
        keep_full: args.keep_full,
        shard: args.shard.as_deref().map(crate::cabinet_bem::parse_shard).transpose()?,
        merge: args.merge,
        log: Log { ndjson: args.progress, quiet: args.quiet, t0: Instant::now() },
        spec,
    };
    if ctx.merge && ctx.shard.is_some() {
        bail!("--merge and --shard do not go together");
    }
    write_provenance(&ctx, &args)?;
    ctx.log.event(json!({"type": "start", "spec": ctx.spec.id, "out": ctx.out, "dry_run": ctx.dry, "shard": ctx.shard, "threads": rayon::current_num_threads()}), || {
        format!(
            "box search: {} · {} · families {} · tiers {} / {}{}{} · {} threads · out {}",
            ctx.spec.id,
            ctx.spec.title,
            ctx.fams.iter().map(|f| f.id.as_str()).collect::<Vec<_>>().join(", "),
            ctx.tier_label(&ctx.screen_tier),
            ctx.tier_label(&ctx.rescore_tier),
            ctx.shard.map_or(String::new(), |(i, n)| format!(" · shard {i}/{n}")),
            if ctx.merge { " · merge" } else { "" },
            rayon::current_num_threads(),
            ctx.out.display()
        )
    });
    if args.bench {
        return bench(&ctx);
    }

    let sample = stage_sample(&ctx)?;
    if until == 0 {
        return Ok(());
    }
    let screen = stage_screen(&ctx, &sample)?;
    if until == 1 {
        return Ok(());
    }
    // 3. bem
    let items = bem_items(&ctx, &sample, &screen);
    stage_header(&ctx, "bem", &format!("{} designs at {}", items.len(), ctx.tier_label(&ctx.screen_tier)));
    let (mut bem, missing) = run_items(&ctx, "bem", "bem", &items, &ctx.screen_tier, ctx.keep_full)?;
    if missing > 0 {
        return waiting(&ctx, "bem", items.len() - missing, items.len());
    }
    if until == 2 {
        return Ok(());
    }
    // 4. local
    let runs = local_runs(&ctx, &bem);
    stage_header(&ctx, "local", &format!("{} runs of up to {} BEM solves", runs.len(), ctx.budget.local_budget));
    let mut local: Vec<Value> = Vec::new();
    let mut missing = 0;
    for (k, r) in runs.iter().enumerate() {
        match local_run(&ctx, r, &mut bem, ctx.owns(k))? {
            Some(v) => local.push(v),
            None => missing += 1,
        }
    }
    if missing > 0 {
        return waiting(&ctx, "local", runs.len() - missing, runs.len());
    }
    if until == 3 {
        return Ok(());
    }
    // 5. rescore
    let items = finalists(&ctx, &bem, &local);
    stage_header(&ctx, "rescore", &format!("{} finalists at {}", items.len(), ctx.tier_label(&ctx.rescore_tier)));
    let (rescore, missing) = run_items(&ctx, "rescore", "rescore", &items, &ctx.rescore_tier, true)?;
    if missing > 0 {
        return waiting(&ctx, "rescore", items.len() - missing, items.len());
    }
    if until == 4 {
        return Ok(());
    }
    // 6. select
    let sel = stage_select(&ctx, &rescore)?;
    if until == 5 {
        return Ok(());
    }
    // 7. export
    export::export(&ctx, &sample, &screen, &bem, &local, &rescore, &sel)?;
    ctx.log.event(json!({"type": "done", "out": ctx.out}), || format!("done: {}", ctx.path("summary.md").display()));
    Ok(())
}

fn stage_header(ctx: &Ctx, stage: &str, what: &str) {
    ctx.log.event(json!({"type": "stage", "stage": stage, "what": what}), || format!("\n== {stage}: {what}"));
}

fn write_provenance(ctx: &Ctx, args: &SearchArgs) -> Result<()> {
    let git = std::process::Command::new("git").args(["rev-parse", "HEAD"]).output().ok().filter(|o| o.status.success()).map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string());
    let dirty = std::process::Command::new("git").args(["status", "--porcelain", "--untracked-files=no"]).output().ok().map(|o| !o.stdout.is_empty());
    let p = json!({
        "spec": args.spec, "spec_id": ctx.spec.id, "spec_hash": format!("{:016x}", fnv(&ctx.spec_text)),
        "git": git, "git_dirty": dirty, "version": env!("CARGO_PKG_VERSION"),
        "args": std::env::args().collect::<Vec<_>>(), "dry_run": ctx.dry,
        "tiers": {"screen": ctx.screen_tier, "rescore": ctx.rescore_tier}, "precision": format!("{:?}", ctx.precision),
        "budget": {"n_valid": ctx.budget.n_valid, "n_bem": ctx.budget.n_bem, "local_budget": ctx.budget.local_budget, "n_select": ctx.budget.n_select, "max_per_family": ctx.budget.max_per_family},
    });
    let name = match ctx.shard {
        Some((i, n)) => format!("provenance.shard-{i}-of-{n}.json"),
        None => "provenance.json".into(),
    };
    write_json(&ctx.path(&name), &p)?;
    std::fs::write(ctx.path("spec.toml"), &ctx.spec_text)?;
    Ok(())
}

// ---------------------------------------------------------------- sample

fn family_seed(ctx: &Ctx, fam: &Family) -> u64 {
    ctx.spec.seed ^ fnv(&fam.id)
}

/// LHS batches of one family until `n_valid` draws are valid.
fn sample_family(ctx: &Ctx, fam: &Family) -> Result<Value> {
    let knobs = ctx.spec.knobs_for(fam);
    let mut rng = Rng::new(family_seed(ctx, fam));
    let n = ctx.budget.n_valid.max(1);
    let mut draws = Vec::new();
    let mut valid = 0;
    let mut reasons_count: BTreeMap<String, usize> = BTreeMap::new();
    for batch in 0..ctx.budget.max_batches {
        for u in sample::lhs(&mut rng, n, knobs.len()) {
            let id = format!("{}-{:04}", fam.id, draws.len());
            let vals = unit_values(&knobs, &u);
            let (d, reasons) = build_design(&ctx.spec, &ctx.base, fam, &vals, &id)?;
            let selected = reasons.is_empty() && valid < ctx.budget.n_valid;
            if selected {
                valid += 1;
            }
            for r in &reasons {
                *reasons_count.entry(reason_key(r)).or_default() += 1;
            }
            let mut rec = json!({
                "id": id, "batch": batch, "unit": u.iter().map(|x| spec::round(*x, 6)).collect::<Vec<_>>(),
                "values": vals.iter().map(|(k, v)| (k.clone(), v.clone())).collect::<serde_json::Map<_, _>>(),
                "valid": reasons.is_empty(), "rejected": reasons, "selected": selected,
                "vb": spec::round(d.box_.vb, 2),
            });
            if selected {
                rec["design"] = serde_json::to_value(&d)?;
            }
            draws.push(rec);
        }
        if valid >= ctx.budget.n_valid {
            break;
        }
    }
    Ok(json!({"family": fam.id, "seed": family_seed(ctx, fam), "draws": draws, "n_drawn": draws.len(), "n_valid": valid, "rejections_by_reason": reasons_count}))
}

fn stage_sample(ctx: &Ctx) -> Result<Value> {
    let key = format!(
        "{:016x}",
        fnv(&format!("{}|{}|{}|{}", ctx.spec_text, ctx.budget.n_valid, ctx.budget.max_batches, ctx.fams.iter().map(|f| f.id.as_str()).collect::<Vec<_>>().join(",")))
    );
    let path = ctx.path("sample.json");
    if let Some(s) = read_json(&path).filter(|s| s["key"] == json!(key)) {
        return Ok(s);
    }
    stage_header(ctx, "sample", &format!("{} valid designs per family", ctx.budget.n_valid));
    let fams: Vec<Value> = ctx.fams.par_iter().map(|f| sample_family(ctx, f)).collect::<Result<_>>()?;
    for f in &fams {
        ctx.log.event(json!({"type": "sample", "family": f["family"], "n_valid": f["n_valid"], "n_drawn": f["n_drawn"], "rejections": f["rejections_by_reason"]}), || {
            let rej: Vec<String> = f["rejections_by_reason"].as_object().into_iter().flatten().map(|(k, v)| format!("{k} {v}")).collect();
            format!("  {}: {} valid of {} drawn · rejected: {}", f["family"].as_str().unwrap_or("?"), f["n_valid"], f["n_drawn"], if rej.is_empty() { "none".into() } else { rej.join(", ") })
        });
        if f["n_valid"].as_u64().unwrap_or(0) < ctx.budget.n_valid as u64 {
            ctx.log.event(json!({"type": "warning", "family": f["family"], "message": "fewer valid designs than n_valid"}), || {
                format!("  warning: {} found only {} valid designs; widen the knobs or relax the rules", f["family"].as_str().unwrap_or("?"), f["n_valid"])
            });
        }
    }
    let s = json!({"key": key, "families": fams.iter().map(|f| (f["family"].as_str().unwrap_or("").to_string(), f.clone())).collect::<serde_json::Map<_, _>>()});
    write_json(&path, &s)?;
    Ok(s)
}

/// Selected draws of a family as items.
fn sampled_items(sample: &Value, fam: &Family) -> Vec<Item> {
    sample["families"][&fam.id]["draws"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|d| d["selected"] == json!(true))
        .filter_map(|d| {
            Some(Item {
                id: d["id"].as_str()?.into(),
                family: fam.id.clone(),
                origin: "sample".into(),
                unit: d["unit"].as_array()?.iter().map(num).collect(),
                design: serde_json::from_value(d["design"].clone()).ok()?,
            })
        })
        .collect()
}

// ---------------------------------------------------------------- screen

fn stage_screen(ctx: &Ctx, sample: &Value) -> Result<Value> {
    let key = format!("{:016x}", fnv(&format!("{}|{}|{}", sample["key"], serde_json::to_string(&ctx.target)?, ctx.scorer.as_str())));
    let path = ctx.path("screen.json");
    if let Some(s) = read_json(&path).filter(|s| s["key"] == json!(key)) {
        return Ok(s);
    }
    let items: Vec<Item> = ctx.fams.iter().flat_map(|f| sampled_items(sample, f)).collect();
    stage_header(ctx, "screen", &format!("lumped model + score of {} designs", items.len()));
    let t = Instant::now();
    let recs: Vec<Value> = items.par_iter().map(|it| evaluate(ctx, it, None).0).collect();
    let n_err = recs.iter().filter(|r| !ok(r)).count();
    ctx.log.event(json!({"type": "screen", "n": recs.len(), "errors": n_err, "seconds": t.elapsed().as_secs_f64()}), || {
        format!("  {} screened in {} ({n_err} unscored)", recs.len(), fmt_s(t.elapsed().as_secs_f64()))
    });
    let s = json!({"key": key, "tier": "lumped", "records": recs.into_iter().map(|r| (r["id"].as_str().unwrap_or("").to_string(), r)).collect::<serde_json::Map<_, _>>()});
    write_json(&path, &s)?;
    Ok(s)
}

// ---------------------------------------------------------------- bem

/// The best `n_bem` screened designs of every family (Pareto first, then utility).
fn bem_items(ctx: &Ctx, sample: &Value, screen: &Value) -> Vec<Item> {
    let mut out = Vec::new();
    for fam in &ctx.fams {
        let items = sampled_items(sample, fam);
        let rows: Vec<select::Row> = items.iter().filter_map(|it| screen["records"].get(&it.id)).filter(|r| ok(r)).map(|r| row_of(ctx, r)).collect();
        let ids = select::rank(&rows, ctx.budget.n_bem);
        out.extend(ids.iter().filter_map(|id| items.iter().find(|it| &it.id == id).cloned()));
    }
    out
}

// ---------------------------------------------------------------- local

struct LocalRun {
    id: String,
    family: String,
    kind: &'static str,
    why: String,
    start: String,
    med_min: f64,
    med_max: f64,
}

/// Two runs per family from the ends of its BEM trade-off.
fn local_runs(ctx: &Ctx, bem: &BTreeMap<String, Value>) -> Vec<LocalRun> {
    let mut runs = Vec::new();
    if ctx.budget.local_budget == 0 {
        return runs;
    }
    for fam in &ctx.fams {
        let rows: Vec<select::Row> = bem.values().filter(|r| r["family"] == json!(fam.id) && r["origin"] == json!("sample") && ok(r)).map(|r| row_of(ctx, r)).collect();
        let med_min = select::median(rows.iter().map(|r| r.kmin).collect());
        let med_max = select::median(rows.iter().map(|r| r.kmax).collect());
        for (kind, start, why) in select::ends(&rows) {
            runs.push(LocalRun { id: format!("{}-{kind}", fam.id), family: fam.id.clone(), kind, why, start, med_min, med_max });
        }
    }
    runs
}

/// One coordinate search (cached in `local/<run>.json`). Its BEM steps are
/// added to `bem`. None when another shard owns it and it is not here yet.
fn local_run(ctx: &Ctx, r: &LocalRun, bem: &mut BTreeMap<String, Value>, compute: bool) -> Result<Option<Value>> {
    let start = bem.get(&r.start).cloned().context("local search start is not in the BEM results")?;
    let key = format!(
        "{:016x}",
        fnv(&format!("{}|{}|{}|{}|{}|{}|{}", r.id, start["key"], ctx.budget.local_budget, ctx.spec.local.step, ctx.spec.local.min_step, r.med_min, r.med_max))
    );
    let path = ctx.path(&format!("local/{}.json", r.id));
    if let Some(v) = read_json(&path).filter(|v| v["key"] == json!(key)) {
        // Make the run's steps available to the rescore stage.
        for s in v["steps"].as_array().into_iter().flatten() {
            if let Some(id) = s["id"].as_str() {
                if let Some(rec) = read_json(&ctx.path(&format!("bem/{id}.json"))) {
                    bem.insert(id.to_string(), rec);
                }
            }
        }
        return Ok(Some(v));
    }
    if !compute {
        return Ok(None);
    }
    let fam = ctx.spec.family(&r.family)?.clone();
    let knobs = ctx.spec.knobs_for(&fam);
    let trade = ctx.spec.trade;
    let objective = |rec: &Value| -> f64 {
        let (a, b) = objectives(ctx, rec);
        if r.kind == "min" {
            a + (r.med_max - b).max(0.0) / trade
        } else {
            -(b - trade * (a - r.med_min).max(0.0))
        }
    };
    let start_obj = objective(&start);
    let start_unit: Vec<f64> = start["unit"].as_array().context("start has no unit point")?.iter().map(num).collect();
    ctx.log.event(json!({"type": "local", "run": r.id, "start": r.start, "objective": start_obj}), || format!("  {}: from {} (objective {start_obj:.4}; {})", r.id, r.start, r.why));
    let mut steps: Vec<Value> = Vec::new();
    let mut rng = Rng::new(ctx.spec.seed ^ fnv(&r.id));
    let mut err: Option<anyhow::Error> = None;
    let res = local::coordinate_search(&start_unit, start_obj, ctx.budget.local_budget, ctx.spec.local.step, ctx.spec.local.min_step, &mut rng, |idx, u, j, step| {
        let id = format!("{}-{}{idx:03}", r.family, if r.kind == "min" { "La" } else { "Lb" });
        let vals = unit_values(&knobs, u);
        let mut srec = json!({"id": id, "knob": knobs[j].path, "step": spec::round(step, 4)});
        let out = match build_design(&ctx.spec, &ctx.base, &fam, &vals, &id) {
            Err(e) => {
                srec["error"] = json!(format!("{e:#}"));
                local::Outcome::Failed
            }
            Ok((_, reasons)) if !reasons.is_empty() => {
                srec["rejected"] = json!(reasons);
                local::Outcome::Rejected
            }
            Ok((d, _)) => {
                let it = Item { id: id.clone(), family: r.family.clone(), origin: format!("local-{}", r.kind), unit: u.iter().map(|x| spec::round(*x, 6)).collect(), design: d };
                match cached(ctx, "bem", &it, &ctx.screen_tier, true, ctx.keep_full) {
                    Err(e) => {
                        err.get_or_insert(e);
                        local::Outcome::Failed
                    }
                    Ok(Some(rec)) if ok(&rec) => {
                        let o = objective(&rec);
                        srec["objective"] = json!(o);
                        srec["objectives"] = rec["objectives"].clone();
                        log_rec(ctx, "local", &format!("{} {}{:+.2}", r.id, knobs[j].path, step), &rec, None);
                        bem.insert(id.clone(), rec);
                        local::Outcome::Value(o)
                    }
                    Ok(rec) => {
                        srec["error"] = rec.map_or(Value::Null, |x| x["error"].clone());
                        local::Outcome::Failed
                    }
                }
            }
        };
        steps.push(srec);
        out
    });
    if let Some(e) = err {
        return Err(e);
    }
    let best = res.best.map(|i| steps[i]["id"].clone()).unwrap_or(json!(r.start));
    let v = json!({
        "key": key, "run": r.id, "family": r.family, "kind": r.kind, "why": r.why, "start": r.start,
        "start_objective": start_obj, "median_min": r.med_min, "median_max": r.med_max,
        "best": best, "best_objective": res.best_objective, "best_unit": res.best_unit,
        "solves": res.solves, "rejected": res.rejected, "attempts": res.attempts, "steps": steps,
    });
    ctx.log.event(json!({"type": "local_done", "run": r.id, "best": v["best"], "objective": res.best_objective, "solves": res.solves}), || {
        format!("  {}: {} {start_obj:.4} -> {} {:.4} ({} solves, {} rejected)", r.id, r.start, v["best"].as_str().unwrap_or("?"), res.best_objective, res.solves, res.rejected)
    });
    write_json(&path, &v)?;
    Ok(Some(v))
}

// ---------------------------------------------------------------- rescore / select

/// The start and best of every local run; the BEM ends without a local search.
fn finalists(ctx: &Ctx, bem: &BTreeMap<String, Value>, local: &[Value]) -> Vec<Item> {
    let mut ids: Vec<String> = Vec::new();
    for fam in &ctx.fams {
        let runs: Vec<&Value> = local.iter().filter(|v| v["family"] == json!(fam.id)).collect();
        if runs.is_empty() {
            let rows: Vec<select::Row> = bem.values().filter(|r| r["family"] == json!(fam.id) && ok(r)).map(|r| row_of(ctx, r)).collect();
            ids.extend(select::ends(&rows).into_iter().map(|e| e.1));
        }
        for v in runs {
            for k in ["best", "start"] {
                if let Some(id) = v[k].as_str() {
                    ids.push(id.to_string());
                }
            }
        }
    }
    let mut seen = std::collections::BTreeSet::new();
    ids.retain(|id| seen.insert(id.clone()));
    ids.iter()
        .filter_map(|id| {
            let r = bem.get(id)?;
            Some(Item {
                id: id.clone(),
                family: r["family"].as_str()?.into(),
                origin: r["origin"].as_str().unwrap_or("").into(),
                unit: r["unit"].as_array()?.iter().map(num).collect(),
                design: serde_json::from_value(r["design"].clone()).ok()?,
            })
        })
        .collect()
}

fn stage_select(ctx: &Ctx, rescore: &BTreeMap<String, Value>) -> Result<Value> {
    let recs: Vec<&Value> = rescore.values().filter(|r| ok(r)).collect();
    let rows: Vec<select::Row> = recs.iter().map(|r| row_of(ctx, r)).collect();
    let (front, util, chosen) = select::select_by_utility(&rows, ctx.budget.n_select, ctx.budget.max_per_family);
    let row_json = |i: usize| json!({"id": rows[i].id, "family": rows[i].family, "objectives": recs[i]["objectives"], "score": recs[i]["score"], "verdict": recs[i]["verdict"], "pareto": front[i], "utility": spec::round(util[i], 4)});
    let sel = json!({
        "tier": ctx.tier_label(&ctx.rescore_tier),
        "objectives": [[ctx.kmin, "min"], [ctx.kmax, "max"]],
        "chosen": chosen.iter().enumerate().map(|(rank, &i)| { let mut v = row_json(i); v["rank"] = json!(rank + 1); v }).collect::<Vec<_>>(),
        "rows": (0..rows.len()).map(row_json).collect::<Vec<_>>(),
    });
    write_json(&ctx.path("select.json"), &sel)?;
    stage_header(ctx, "select", &format!("{} of {} finalists", chosen.len(), rows.len()));
    for (rank, &i) in chosen.iter().enumerate() {
        ctx.log.event(json!({"type": "chosen", "rank": rank + 1, "id": rows[i].id}), || {
            format!("  {}. {}  {} {:.2}  {} {:.1}{}", rank + 1, rows[i].id, ctx.kmin, rows[i].kmin, ctx.kmax, rows[i].kmax, if front[i] { "  (Pareto)" } else { "" })
        });
    }
    Ok(sel)
}

// ---------------------------------------------------------------- bench

fn bench(ctx: &Ctx) -> Result<()> {
    let fam = ctx.fams.first().context("no family")?;
    let knobs = ctx.spec.knobs_for(fam);
    // The mid point, else the first valid draw.
    let mut found: Option<Item> = None;
    let mid = vec![0.5; knobs.len()];
    let mut rng = Rng::new(family_seed(ctx, fam));
    let mut candidates = vec![mid];
    candidates.extend(sample::lhs(&mut rng, 64, knobs.len()));
    for u in candidates {
        let (d, reasons) = build_design(&ctx.spec, &ctx.base, fam, &unit_values(&knobs, &u), &format!("{}-bench", fam.id))?;
        if reasons.is_empty() {
            found = Some(Item { id: d.name.clone(), family: fam.id.clone(), origin: "bench".into(), unit: u, design: d });
            break;
        }
    }
    let it = found.context("no valid design found for the bench")?;
    let t = Instant::now();
    let n = 5;
    for _ in 0..n {
        evaluate(ctx, &it, None);
    }
    let lumped_s = t.elapsed().as_secs_f64() / n as f64;
    let mut tiers: Vec<String> = vec![ctx.screen_tier.clone()];
    if ctx.rescore_tier != ctx.screen_tier {
        tiers.push(ctx.rescore_tier.clone());
    }
    let mut per_tier = BTreeMap::new();
    for tier in &tiers {
        ctx.log.event(json!({"type": "bench", "tier": tier}), || format!("  bench: {} at {} ...", it.id, ctx.tier_label(tier)));
        let (rec, _) = evaluate(ctx, &it, Some(tier));
        if let Some(e) = rec["error"].as_str() {
            bail!("bench at {tier}: {e}");
        }
        per_tier.insert(tier.clone(), num(&rec["seconds"]));
    }
    let nf = ctx.fams.len() as f64;
    let b = &ctx.budget;
    let ts = per_tier[&ctx.screen_tier];
    let tr = per_tier[&ctx.rescore_tier];
    let n_screen = nf * b.n_valid as f64;
    let n_bem = nf * (b.n_bem as f64 + 2.0 * b.local_budget as f64);
    let n_rescore = nf * 4.0;
    let total = n_screen * lumped_s + n_bem * ts + n_rescore * tr;
    let v = json!({"design": it.id, "lumped_s": lumped_s, "bem_s": per_tier, "estimate": {"screen": n_screen, "bem_solves": n_bem, "rescore": n_rescore, "total_s": total}, "threads": rayon::current_num_threads()});
    write_json(&ctx.path("bench.json"), &v)?;
    ctx.log.event(json!({"type": "bench_done", "bench": v}), || {
        let mut s = format!("\nbench ({} threads): lumped {:.1} ms", rayon::current_num_threads(), lumped_s * 1e3);
        for (t, x) in &per_tier {
            s.push_str(&format!(" · {} {}", ctx.tier_label(t), fmt_s(*x)));
        }
        s.push_str(&format!(
            "\nestimate: {n_screen:.0} screens + {n_bem:.0} BEM at {} + ~{n_rescore:.0} at {} ≈ {} on this machine (divide by the number of shards)",
            ctx.screen_tier,
            ctx.rescore_tier,
            fmt_s(total)
        ));
        s
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tiny(out: &Path, extra: &[&str]) -> SearchArgs {
        let spec = concat!(env!("CARGO_MANIFEST_DIR"), "/../../specs/ehr1.toml");
        let mut argv = vec!["x", spec, "--out", out.to_str().unwrap(), "--dry-run", "-q", "--n-valid", "6", "--n-bem", "2", "--local-budget", "3", "--n-select", "3"];
        argv.extend_from_slice(extra);
        #[derive(clap::Parser)]
        struct P {
            #[command(flatten)]
            a: SearchArgs,
        }
        <P as clap::Parser>::parse_from(argv).a
    }

    fn tmp(name: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("horn-search-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&p);
        p
    }

    #[test]
    fn dry_run_end_to_end_is_deterministic_and_resumable() {
        let t = Instant::now();
        let a = tmp("a");
        run(tiny(&a, &[])).unwrap();
        let sel = read_json(&a.join("select.json")).unwrap();
        assert!(!sel["chosen"].as_array().unwrap().is_empty(), "{sel}");
        assert!(a.join("summary.md").exists());
        let first = sel["chosen"][0]["id"].as_str().unwrap();
        let dir = std::fs::read_dir(a.join("export")).unwrap().next().unwrap().unwrap().path();
        assert!(dir.join("design.json").exists() && dir.join("cabinet.stl").exists() && dir.join("summary.md").exists(), "{first}");
        // Same seed, same sample.
        let b = tmp("b");
        run(tiny(&b, &["--until", "sample"])).unwrap();
        assert_eq!(read_json(&a.join("sample.json")), read_json(&b.join("sample.json")));
        // Resuming recomputes nothing.
        let before = std::fs::metadata(a.join("bem")).unwrap().modified().unwrap();
        run(tiny(&a, &[])).unwrap();
        assert_eq!(read_json(&a.join("select.json")).unwrap(), sel);
        assert_eq!(std::fs::metadata(a.join("bem")).unwrap().modified().unwrap(), before);
        assert!(t.elapsed().as_secs() < 60, "took {:?}", t.elapsed());
        let _ = std::fs::remove_dir_all(&a);
        let _ = std::fs::remove_dir_all(&b);
    }

    #[test]
    fn shards_then_merge_equal_one_process() {
        let one = tmp("one");
        run(tiny(&one, &[])).unwrap();
        let sh = tmp("sh");
        // Shards on a shared --out: each stops at the first barrier it cannot pass, until all are done.
        for _ in 0..4 {
            run(tiny(&sh, &["--shard", "0/2"])).unwrap();
            run(tiny(&sh, &["--shard", "1/2"])).unwrap();
        }
        run(tiny(&sh, &["--merge"])).unwrap();
        let strip = |mut v: Value| {
            for r in v["rows"].as_array_mut().unwrap() {
                r.as_object_mut().unwrap().remove("seconds");
            }
            v
        };
        assert_eq!(strip(read_json(&sh.join("select.json")).unwrap()), strip(read_json(&one.join("select.json")).unwrap()));
        let _ = std::fs::remove_dir_all(&one);
        let _ = std::fs::remove_dir_all(&sh);
    }

    #[test]
    fn merge_fails_when_results_are_missing() {
        let d = tmp("missing");
        run(tiny(&d, &["--until", "screen"])).unwrap();
        let e = run(tiny(&d, &["--merge"])).unwrap_err().to_string();
        assert!(e.contains("missing"), "{e}");
        let _ = std::fs::remove_dir_all(&d);
    }
}
