"""Start a study: copy `studies/_template/` to `studies/<date>-<slug>/`.

    python3 -m probes.new_study port-mesh                       (from tools/acoustic-probes; today's date)
    python3 -m probes.new_study port-mesh --date 2027-01-05 --title "Damping mesh in the ports"

The slug is lowercase letters, digits and dashes. `{{slug}}`, `{{date}}`, `{{name}}` and `{{title}}` in the
template's files are filled in. An existing folder is never overwritten.
"""

from __future__ import annotations

import argparse
import datetime
import re
import shutil
from pathlib import Path

from .paths import STUDIES, TEMPLATE

SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def new_study(slug: str, date: str | None = None, title: str | None = None, studies: Path = STUDIES, template: Path = TEMPLATE) -> Path:
    """Create the folder and return its path. Raises ValueError on a bad slug or date, FileExistsError if it exists."""
    if not SLUG.fullmatch(slug):
        raise ValueError(f"slug {slug!r}: use lowercase letters, digits and dashes, like 'port-mesh'")
    date = date or datetime.date.today().isoformat()
    datetime.date.fromisoformat(date)  # ValueError if it is not YYYY-MM-DD
    name = f"{date}-{slug}"
    dest = Path(studies) / name
    if dest.exists():
        raise FileExistsError(f"{dest} exists")
    fill = {"{{slug}}": slug, "{{date}}": date, "{{name}}": name, "{{title}}": title or slug.replace("-", " ").capitalize()}
    shutil.copytree(template, dest, ignore=shutil.ignore_patterns("__pycache__"))
    for p in sorted(dest.rglob("*")):
        if p.is_file():
            text = p.read_text()
            for key, value in fill.items():
                text = text.replace(key, value)
            p.write_text(text)
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--title")
    a = ap.parse_args(argv)
    try:
        dest = new_study(a.slug, a.date, a.title)
    except (ValueError, FileExistsError) as e:
        raise SystemExit(str(e))
    print(dest)
    for p in sorted(dest.iterdir()):
        print("  ", p.name)


if __name__ == "__main__":
    main()
