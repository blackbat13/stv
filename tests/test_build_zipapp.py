import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build_zipapp.py"
SPECIFICATION = """
Agent A:
LOCAL: [x]
PERSISTENT: [x]
INITIAL: [x:=0]
init q0
go: q0 -> q1 [x:=1]
stay: q1 -> q1
FORMULA: <<A>><>x==1
"""


class BuildZipappTests(unittest.TestCase):
    def test_build_and_run_outside_repository_without_site_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = subprocess.run([sys.executable, str(BUILD)], cwd=root, text=True,
                                   capture_output=True, timeout=30)
            self.assertEqual(build.returncode, 0, build.stderr)
            archive = root / "stv.pyz"
            with zipfile.ZipFile(archive) as package:
                names = set(package.namelist())
            self.assertIn("__main__.py", names)
            self.assertIn("verify_async.py", names)
            self.assertIn("stv/models/asynchronous/dot_graph.py", names)
            self.assertFalse(any(name.startswith("tests/") or "__pycache__" in name for name in names))

            spec = root / "model.stv"
            spec.write_text(SPECIFICATION, encoding="utf-8")
            for arguments, expected in (([], "Verification: skipped"),
                                        (["--verify", "--algorithm", "domino"], "Domino DFS: True")):
                with self.subTest(arguments=arguments):
                    dot_dir = root / ("verified" if arguments else "generated")
                    result = subprocess.run([sys.executable, "-I", "-S", str(archive), str(spec),
                                             "--dot-dir", str(dot_dir), *arguments],
                                            cwd=root, text=True, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(expected, result.stdout)
                    self.assertTrue((dot_dir / "model-GlobalModel.dot").is_file())
                    self.assertTrue((dot_dir / "model-LocalModel_A.dot").is_file())
            result = subprocess.run([sys.executable, "-I", "-S", str(archive),
                                     "--synchronous", "tianji", "--horses", "2", "--verify",
                                     "--dot-dir", str(root / "synchronous")],
                                    cwd=root, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Formula: <<TianJi>> F win", result.stdout)
            self.assertTrue((root / "synchronous" / "tianji-GlobalModel.dot").is_file())

    def test_custom_path_does_not_overwrite_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "custom.pyz"
            archive.write_text("existing", encoding="utf-8")
            result = subprocess.run([sys.executable, str(BUILD), str(archive)], cwd=directory,
                                    text=True, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("could not build zipapp", result.stderr)
            self.assertEqual(archive.read_text(encoding="utf-8"), "existing")
            fresh = Path(directory) / "fresh.pyz"
            result = subprocess.run([sys.executable, str(BUILD), str(fresh)], cwd=directory,
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(zipfile.is_zipfile(fresh))

    def test_missing_source_package_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            copied_script = root / "build_zipapp.py"
            copied_script.write_bytes(BUILD.read_bytes())
            result = subprocess.run([sys.executable, str(copied_script)], cwd=root, text=True,
                                    capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("project package not found", result.stderr)
            self.assertFalse((root / "stv.pyz").exists())


if __name__ == "__main__":
    unittest.main()
