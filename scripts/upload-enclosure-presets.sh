#!/usr/bin/env bash
# Upload the headless-BEM enclosure proposals (examples/enclosures/*.json) to
# the studio's saved-design library (Vercel Blob, waveopt/designs/<name>.json),
# where the studio's Load menu lists them. Needs WAVEOPT_BLOB_TOKEN or
# BLOB_READ_WRITE_TOKEN. Each design is saved under its "name".
set -euo pipefail
cd "$(dirname "$0")/.."
token="${WAVEOPT_BLOB_TOKEN:-${BLOB_READ_WRITE_TOKEN:-}}"
[ -n "$token" ] || { echo "set WAVEOPT_BLOB_TOKEN" >&2; exit 1; }
prefix="${WAVEOPT_DESIGNS_PREFIX:-waveopt/designs/}"
for f in "${@:-examples/enclosures/*.json}"; do
  for g in $f; do
    name=$(python3 -c 'import json,re,sys; print(re.sub(r"[^A-Za-z0-9 _.-]+", "", json.load(open(sys.argv[1]))["name"]).strip())' "$g")
    path=$(python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "${prefix}${name}.json")
    curl -sS --fail-with-body -X PUT "https://blob.vercel-storage.com/?pathname=${path}" \
      -H "authorization: Bearer ${token}" -H "x-api-version: 12" -H "x-vercel-blob-access: private" \
      -H "x-add-random-suffix: 0" -H "x-allow-overwrite: 1" -H "x-content-type: application/json" \
      --data-binary @"$g" > /dev/null
    echo "uploaded ${prefix}${name}.json"
  done
done
