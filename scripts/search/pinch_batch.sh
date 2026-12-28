#!/usr/bin/env bash
# Run the throat-pinch study's searches, one single-threaded solve per core (see pinch_study.py).
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="${PINCH_OUT:-runs/pinch-study}"; EVALS="${EVALS:-220}"; JOBS="${JOBS:-$(nproc)}"
mkdir -p "$OUT/log"
printf '%s\n' ${RUNS:-rect:smooth:1 rect:pinch:1 square:smooth:1 square:pinch:1 rect:smooth:2 rect:pinch:2 \
  square:smooth:2 square:pinch:2 rect:petal:1 square:petal:1 rect:smooth:3 rect:pinch:3} |
  xargs -P "$JOBS" -I{} bash -c 'IFS=: read -r b a s <<<"{}"; python/.venv/bin/python scripts/search/pinch_study.py search \
    --build "$b" --arm "$a" --seed "$s" --evals '"$EVALS"' >'"$OUT"'/log/$b-$a-$s.log 2>&1 || echo "failed {}"'
