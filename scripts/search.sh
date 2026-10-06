#!/usr/bin/env bash
# Batch BEM design search on RunPod GPUs. See docs/search.md.
#
#   scripts/search.sh run <label> [search args…]   start in the background (diverse mode by default)
#   scripts/search.sh status <label>               progress, spend, pods
#   scripts/search.sh stop <label>                 stop cleanly (pods are deleted)
#   scripts/search.sh validate <label> [args…]     fine-mesh check of the finalists of a finished run
#   scripts/search.sh gallery <label>              rebuild gallery.html + contact-sheet.png
#   scripts/search.sh upload <label>               copy results to the blob store (needs a token)
#   scripts/search.sh bundle <label>               tar.gz of gallery + STLs + designs, for copying
#   scripts/search.sh pods [--kill]                list (or delete) waveopt-search-* pods
#
# Arguments after the label go to `python -m waveopt_studio search` and
# override the defaults below (argparse keeps the last value of a flag).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"
PY="$ROOT/python/.venv/bin/python"
RUNS="${WAVEOPT_RUNS:-$ROOT/runs}/search"

# The settings of the diverse1 run (3 pods ≈ $2.2/h, ~300 Quick solves/min).
DEFAULTS=(--mode diverse --pods 3 --pod-workers 3 --slots-per-pod 5
          --budget-usd 10 --hours 3.5 --min-hours 2 --stall-minutes 30
          --seeds 1500 --validate)

die() { echo "error: $*" >&2; exit 1; }
need_label() { [ -n "${1:-}" ] || die "missing <label>"; }
pid_of() { [ -f "$RUNS/$1.pid" ] && cat "$RUNS/$1.pid" || true; }
running() { local p; p="$(pid_of "$1")"; [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }

preflight() {
  [ -x "$PY" ] || die "no python/.venv: run scripts/setup-local.sh (needs Python ≥ 3.11)"
  echo "building horn-cli + horn-bem…"
  cargo build --release -p horn-cli -p horn-bem 2>&1 | grep -E "^error" && die "cargo build failed" || true
  if printf '%s\n' "$@" | grep -qx -- "--backend" && printf '%s\n' "$@" | grep -qx rust; then
    return
  fi
  [ -n "${RUNPOD_API_KEY:-}" ] || die "RUNPOD_API_KEY is not set"
  "$PY" - <<'EOF'
from waveopt_studio.runpod.client import RunPodClient
c = RunPodClient()
print(f"RunPod balance ${c.balance():.2f}")
left = [p["name"] for p in c.pods() if p.get("name", "").startswith("waveopt-search-")]
if left:
    raise SystemExit(f"search pods already running: {left} (scripts/search.sh pods --kill)")
EOF
  if [ -z "${WAVEOPT_BLOB_TOKEN:-${BLOB_READ_WRITE_TOKEN:-}}" ]; then
    echo "note: no blob token set; results stay local (scripts/search.sh upload <label> later)"
  fi
}

cmd="${1:-}"; shift || true
case "$cmd" in
  run)
    label="${1:-}"; need_label "$label"; shift
    running "$label" && die "$label is already running (pid $(pid_of "$label"))"
    preflight "$@"
    mkdir -p "$RUNS"
    # Remember the arguments: resume and validate must use the same mode/space.
    printf '%s\n' "${DEFAULTS[@]}" "$@" > "$RUNS/$label.args"
    mapfile -t args < "$RUNS/$label.args"
    nohup "$PY" -u -m waveopt_studio search --label "$label" "${args[@]}" >> "$RUNS/$label.log" 2>&1 &
    echo $! > "$RUNS/$label.pid"
    echo "started $label (pid $!) → $RUNS/$label.log"
    echo "  progress:  scripts/search.sh status $label"
    echo "  stop:      scripts/search.sh stop $label   (re-running 'run $label' resumes)"
    ;;
  status)
    label="${1:-}"; need_label "$label"
    if running "$label"; then echo "$label: running (pid $(pid_of "$label"))"; else echo "$label: not running"; fi
    [ -f "$RUNS/$label.log" ] && grep -E "min\] |validate\]|validation:|^done:|spent|stopped|^wrote|Traceback|SystemExit" "$RUNS/$label.log" | tail -n 6 | cut -c1-260
    "$0" pods
    ;;
  stop)
    label="${1:-}"; need_label "$label"
    p="$(pid_of "$label")"
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
      kill -TERM "$p"
      echo "sent SIGTERM to $p; waiting for pods to be deleted…"
      while kill -0 "$p" 2>/dev/null; do sleep 2; done
    else
      echo "$label is not running"
    fi
    "$0" pods
    ;;
  validate)
    label="${1:-}"; need_label "$label"; shift
    [ -f "$RUNS/$label.args" ] || die "no $RUNS/$label.args (was it started with this script?)"
    running "$label" && die "$label is still running"
    preflight "$@"
    mapfile -t args < "$RUNS/$label.args"
    "$PY" -u -m waveopt_studio search --label "$label" "${args[@]}" --no-search --validate "$@" 2>&1 | tee -a "$RUNS/$label.log" | grep -vE "^20[0-9]{2}-"
    ;;
  gallery)
    label="${1:-}"; need_label "$label"
    "$PY" -m waveopt_studio search --gallery "$label" 2>&1 | grep -vE "^20[0-9]{2}-"
    if command -v google-chrome >/dev/null; then
      "$PY" scripts/dev/search_sheet.py "$label" || echo "contact sheet failed (gallery is fine)"
    fi
    ;;
  sheet)
    label="${1:-}"; need_label "$label"
    "$PY" scripts/dev/search_sheet.py "$label"
    ;;
  upload)
    label="${1:-}"; need_label "$label"
    [ -n "${WAVEOPT_BLOB_TOKEN:-${BLOB_READ_WRITE_TOKEN:-}}" ] || die "set WAVEOPT_BLOB_TOKEN (or BLOB_READ_WRITE_TOKEN)"
    "$PY" -m waveopt_studio search --upload "$label" 2>&1 | grep -vE "^20[0-9]{2}-"
    ;;
  bundle)
    label="${1:-}"; need_label "$label"
    out="$RUNS/waveopt-search-$label.tgz"
    tmp="$(mktemp -d)"; mkdir "$tmp/waveopt-search-$label"
    for f in gallery.html stl designs contact-sheet.png; do
      [ -e "$RUNS/$label/$f" ] && cp -r "$RUNS/$label/$f" "$tmp/waveopt-search-$label/"
    done
    tar -czf "$out" -C "$tmp" "waveopt-search-$label"; rm -rf "$tmp"
    echo "$out ($(du -h "$out" | cut -f1))"
    ;;
  pods)
    "$PY" - "${1:-}" <<'EOF'
import sys
from waveopt_studio.runpod.client import RunPodClient
c = RunPodClient()
pods = [p for p in c.pods() if p.get("name", "").startswith("waveopt-")]
for p in pods:
    print(f"pod {p['name']} {p['id']} {p.get('desiredStatus')} ${p.get('costPerHr', '?')}/h")
if not pods:
    print("no waveopt pods running")
if sys.argv[1:] == ["--kill"]:
    for p in pods:
        if p["name"].startswith("waveopt-search-"):
            c.delete_pod(p["id"])
            print(f"deleted {p['name']}")
EOF
    ;;
  *)
    sed -n '2,15p' "$0"; exit 1 ;;
esac
