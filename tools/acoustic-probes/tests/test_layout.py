"""The layout rules of studies/README.md, and the scaffold.

    python3 -m unittest discover -s tests      (from tools/acoustic-probes)
"""

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/acoustic-probes

from probes import new_study, paths  # noqa: E402

STDLIB = set(sys.stdlib_module_names)


def imports(path: Path) -> set[str]:
    """Top-level names of the modules a file imports."""
    out = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            out.add(node.module.split(".")[0])
    return out


def studies() -> list[Path]:
    return sorted(p for p in paths.STUDIES.iterdir() if p.is_dir() and not p.name.startswith("_"))


class Paths(unittest.TestCase):
    def test_the_tree_is_where_paths_says(self):
        self.assertEqual(paths.TOOL.name, "acoustic-probes")
        self.assertTrue((paths.TOOL / "Cargo.toml").exists())
        self.assertTrue((paths.ROOT / "crates").is_dir())
        self.assertTrue(paths.DRIVERS.exists())
        self.assertTrue(paths.TEMPLATE.is_dir())
        self.assertEqual(paths.RUNS, paths.ROOT / "runs" / "probes")
        self.assertEqual(paths.MID, paths.RUNS / "mid")


class Studies(unittest.TestCase):
    def test_there_are_studies_and_each_is_dated(self):
        names = [p.name for p in studies()]
        self.assertGreaterEqual(len(names), 4)
        for n in names:
            self.assertRegex(n, r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+(-[a-z0-9]+)*$")

    def test_each_study_has_its_record(self):
        for s in studies():
            for f in ("README.md", "FINDINGS.md"):
                self.assertTrue((s / f).exists(), f"{s.name} has no {f}")
            self.assertTrue(list(s.glob("*.py")), f"{s.name} has no script")

    def test_a_study_imports_the_library_and_its_own_files_only(self):
        for s in studies() + [paths.TEMPLATE]:
            own = {p.stem for p in s.glob("*.py")}
            for script in s.glob("*.py"):
                foreign = imports(script) - STDLIB - own - {"probes"}
                self.assertFalse(foreign, f"{script.relative_to(paths.TOOL)} imports {sorted(foreign)}: a study may import `probes` and its own files only")

    def test_no_study_script_shadows_a_standard_module_or_the_library(self):
        """A script's folder comes first on the import path when it runs, so its files must not be named like
        a standard module or like the `probes` package."""
        for s in studies() + [paths.TEMPLATE]:
            for script in s.glob("*.py"):
                self.assertNotIn(script.stem, STDLIB | {"probes"}, f"{script.relative_to(paths.TOOL)} shadows a module")

    def test_the_library_does_not_import_a_study(self):
        own = {p.stem for s in studies() for p in s.glob("*.py")}
        for mod in (paths.TOOL / "probes").glob("*.py"):
            self.assertFalse(imports(mod) & own, f"probes/{mod.name} imports a study module")


class Scaffold(unittest.TestCase):
    def test_new_study_copies_the_template_and_fills_it_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = new_study.new_study("port-mesh", date="2027-01-05", title="Damping mesh in the ports", studies=Path(tmp))
            self.assertEqual(dest.name, "2027-01-05-port-mesh")
            self.assertEqual({p.name for p in dest.iterdir()}, {p.name for p in paths.TEMPLATE.iterdir() if p.name != "__pycache__"})
            for p in dest.iterdir():
                self.assertNotIn("{{", p.read_text(), p.name)
            self.assertIn("Damping mesh in the ports", (dest / "FINDINGS.md").read_text())
            self.assertIn("studies/2027-01-05-port-mesh/study.py", (dest / "study.py").read_text())
            ast.parse((dest / "study.py").read_text())

    def test_it_dates_the_folder_today_by_default(self):
        import datetime

        with tempfile.TemporaryDirectory() as tmp:
            dest = new_study.new_study("x1", studies=Path(tmp))
            self.assertEqual(dest.name, f"{datetime.date.today().isoformat()}-x1")

    def test_it_refuses_a_bad_slug_a_bad_date_and_an_existing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ("Port Mesh", "port_mesh", "-x", "x-", ""):
                with self.assertRaises(ValueError):
                    new_study.new_study(bad, date="2027-01-05", studies=Path(tmp))
            with self.assertRaises(ValueError):
                new_study.new_study("ok", date="5 Jan", studies=Path(tmp))
            new_study.new_study("ok", date="2027-01-05", studies=Path(tmp))
            with self.assertRaises(FileExistsError):
                new_study.new_study("ok", date="2027-01-05", studies=Path(tmp))


if __name__ == "__main__":
    unittest.main()
