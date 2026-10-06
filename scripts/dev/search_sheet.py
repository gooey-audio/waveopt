"""Contact sheet of a search gallery: the 3D view of every selected design
side by side (runs/search/<label>/contact-sheet.png).

    python/.venv/bin/python scripts/dev/search_sheet.py <label>

Renders each card with headless Chrome (WebGL via SwiftShader). Every design
is moved to the top of a temporary copy of the page in turn, because the cards
are built by script after load and very tall screenshots repeat content.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from waveopt_studio.search import SEARCH_DIR  # noqa: E402

TILE_W, TILE_H, COLS = 300, 320, 5


def render_card(page: str, data: dict, i: int, tmp: Path, budget_ms: int = 8000) -> Image.Image:
    d = json.loads(json.dumps(data))
    d["items"] = d["items"][i:] + d["items"][:i]
    for k in ("table", "intro"):
        d["meta"].pop(k, None)
    html = tmp / f"card{i}.html"
    html.write_text(page.replace("__SHEET_DATA__", json.dumps(d).replace("</", "<\\/")))
    png = tmp / f"card{i}.png"
    subprocess.run(
        ["google-chrome", "--headless=new", "--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader",
         "--window-size=1400,1000", f"--virtual-time-budget={budget_ms}", f"--screenshot={png}", f"file://{html}"],
        capture_output=True, timeout=120, check=False,
    )
    im = Image.open(png).convert("RGB")
    a = np.asarray(im).astype(int)
    col = a[:, 90, :]
    top = next(y for y in range(40, a.shape[0]) if abs(col[y] - col[y - 1]).sum() > 12)
    tile = np.asarray(im.crop((80, top + 40, 650, top + 600)))
    # drop rows below the WebGL canvas (rendered black)
    keep = np.where(tile.reshape(tile.shape[0], -1).max(axis=1) > 30)[0]
    return Image.fromarray(tile[: keep[-1] + 1] if len(keep) else tile)


def main(label: str) -> Path:
    root = SEARCH_DIR / label
    page = (root / "gallery.html").read_text()
    m = re.search(r'(<script type="application/json" id="data">)(.*?)(</script>)', page, re.S)
    data = json.loads(m.group(2).replace("<\\/", "</"))
    template = page[: m.start(2)] + "__SHEET_DATA__" + page[m.end(2):]
    n = len(data["items"])
    rows = (n + COLS - 1) // COLS
    sheet = Image.new("RGB", (TILE_W * COLS, TILE_H * rows), "white")
    draw = ImageDraw.Draw(sheet)
    with tempfile.TemporaryDirectory() as t:
        for i in range(n):
            tile = render_card(template, data, i, Path(t))
            for budget in (15000, 30000):  # the WebGL view sometimes isn't drawn yet
                if np.asarray(tile.convert("L")).std() > 8:
                    break
                tile = render_card(template, data, i, Path(t), budget)
            tile = tile.resize((TILE_W - 4, int((TILE_W - 4) * tile.height / tile.width)))
            if tile.height > TILE_H - 4:
                tile = tile.crop((0, 0, TILE_W - 4, TILE_H - 4))
            x, y = (i % COLS) * TILE_W, (i // COLS) * TILE_H
            sheet.paste(tile, (x + 2, y + 2 + (TILE_H - 4 - tile.height) // 2))
            draw.text((x + 8, y + 6), f"#{i + 1}", fill=(40, 40, 40))
            print(f"  card {i + 1}/{n}", flush=True)
    out = root / "contact-sheet.png"
    sheet.save(out)
    print(f"wrote {out}")
    return out


if __name__ == "__main__":
    main(sys.argv[1])
