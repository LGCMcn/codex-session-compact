import importlib.util
from pathlib import Path
import tempfile
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dest = Path(self.temp.name) / "skills"

    def test_first_install_copies_only_allowlist(self):
        target, backup = installer.install(ROOT, self.dest)
        self.assertIsNone(backup)
        self.assertEqual(sorted(str(p.relative_to(target)).replace("\\", "/") for p in target.rglob("*") if p.is_file()), sorted(installer.FILES))

    def test_update_preserves_old_skill(self):
        target, _ = installer.install(ROOT, self.dest)
        (target / "local-note.txt").write_text("preserve", encoding="utf-8")
        target, backup = installer.install(ROOT, self.dest)
        self.assertEqual((backup / "local-note.txt").read_text(encoding="utf-8"), "preserve")
        self.assertFalse((target / "local-note.txt").exists())

    def test_failed_activation_restores_old_version(self):
        target, _ = installer.install(ROOT, self.dest)
        (target / "local-note.txt").write_text("preserve", encoding="utf-8")
        original = Path.rename
        def fail_stage(path, dest):
            if path.name.startswith(".session-compact-stage-"):
                raise OSError("injected activation failure")
            return original(path, dest)
        with patch.object(Path, "rename", fail_stage):
            with self.assertRaises(OSError):
                installer.install(ROOT, self.dest)
        self.assertEqual((target / "local-note.txt").read_text(encoding="utf-8"), "preserve")

    def test_ascii_console_does_not_fail_after_install(self):
        env = dict(os.environ, PYTHONIOENCODING="ascii")
        result = subprocess.run([sys.executable, str(ROOT / "install.py"), "--skills-dir", str(self.dest)],
                                capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr.decode("ascii", errors="replace"))
        self.assertTrue((self.dest / "session-compact" / "SKILL.md").is_file())

    def test_invalid_source_leaves_target_untouched(self):
        target, _ = installer.install(ROOT, self.dest)
        before = (target / "SKILL.md").read_bytes()
        with self.assertRaises(ValueError):
            installer.install(Path(self.temp.name) / "missing", self.dest)
        self.assertEqual((target / "SKILL.md").read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
