import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from gui_inputs import resolve_inputs


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        (self.base / "a.dbc").touch()
        (self.base / "log").mkdir()
        (self.base / "log/a.blf").touch()

    def test_default(self):
        d, logs = resolve_inputs(self.base)
        self.assertEqual(d.name, "a.dbc")
        self.assertEqual(len(logs), 1)

    def test_only_dbc_selected(self):
        p = self.base / "b.dbc"
        p.touch()
        d, logs = resolve_inputs(self.base, p)
        self.assertEqual(d, p)
        self.assertEqual(logs[0].name, "a.blf")

    def test_only_logs_selected(self):
        p = self.base / "custom.BLF"
        p.touch()
        d, logs = resolve_inputs(self.base, logs=[p])
        self.assertEqual(d.name, "a.dbc")
        self.assertEqual(logs, [p])

    def test_ambiguous_dbc(self):
        (self.base / "b.dbc").touch()
        with self.assertRaises(ValueError):
            resolve_inputs(self.base)

    def test_case_and_fallback(self):
        (self.base / "log/a.blf").unlink()
        (self.base / "log").rmdir()
        (self.base / "Log").mkdir()
        (self.base / "Log/b.BLF").touch()
        self.assertEqual(resolve_inputs(self.base)[1][0].name, "b.BLF")

    def test_duplicate_basename(self):
        p = self.base / "a.blf"
        p.touch()
        with self.assertRaises(ValueError):
            resolve_inputs(self.base, logs=[p, self.base / "log/a.blf"])

    def test_missing_log(self):
        with self.assertRaises(ValueError):
            resolve_inputs(self.base, logs=[self.base / "missing.blf"])


if __name__ == "__main__":
    unittest.main()
