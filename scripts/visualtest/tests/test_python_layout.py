"""Keep Python responsibilities bounded and every entry point usable from any cwd."""

import ast
import subprocess
import sys
import tempfile
import unittest

from terrain_tools.ecoregions import normalize_eco_id, parse_hex_rgb, rgb_to_int
from visualtest.runtime.paths import PROJECT_ROOT, SCRIPT_ROOT

MAX_MODULE_LINES = 700


class PythonLayoutTests(unittest.TestCase):
    def test_python_modules_stay_within_the_maintained_size_budget(self):
        oversized = []
        for directory in (PROJECT_ROOT / "scripts", PROJECT_ROOT / "tools"):
            for path in directory.rglob("*.py"):
                if {"build", "evidence", "__pycache__"} & set(path.parts):
                    continue
                lines = len(path.read_text(encoding="utf-8-sig").splitlines())
                if lines > MAX_MODULE_LINES:
                    oversized.append(f"{path.relative_to(PROJECT_ROOT)}: {lines}")
        self.assertEqual(
            [],
            oversized,
            "Split the owning responsibility into cohesive modules before extending it.",
        )

    def test_library_imports_do_not_modify_the_module_search_path(self):
        changes = []
        for path in SCRIPT_ROOT.rglob("*.py"):
            if "tests" in path.relative_to(SCRIPT_ROOT).parts or path.name == "cli.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if ast.unparse(node.func) in {"sys.path.insert", "sys.path.append"}:
                        changes.append(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual([], changes)

    def test_source_and_installed_module_entry_points_work_outside_the_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            for command in (
                [sys.executable, str(SCRIPT_ROOT / "cli.py"), "--help"],
                [sys.executable, "-m", "visualtest", "--help"],
            ):
                with self.subTest(command=command):
                    result = subprocess.run(
                        command,
                        cwd=directory,
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=30,
                    )
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertIn("preview", result.stdout)
                    self.assertIn("verify", result.stdout)


class EcoregionEncodingTests(unittest.TestCase):
    def test_csv_and_raster_builders_share_exact_color_and_id_encodings(self):
        self.assertEqual(123, normalize_eco_id("123.0"))
        self.assertEqual((1, 171, 239), parse_hex_rgb(" #01abEF "))
        self.assertEqual(0x01ABEF, rgb_to_int(parse_hex_rgb("#01ABEF")))
        for value in ("", "12.5", "unknown"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_eco_id(value)
        for value in ("01ABEF", "#01AB", "#GG00EF"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_hex_rgb(value)


if __name__ == "__main__":
    unittest.main()
