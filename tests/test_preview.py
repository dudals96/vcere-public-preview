"""Public preview acceptance checks. Uses only the fictional bundled demo."""
import copy
import json
import io
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

from vcere.capsule import check_capsule, render_markdown
from vcere.evidence import EvidenceError, parse_unittest_result
from vcere.runtests import run

ROOT = Path(__file__).resolve().parents[1]


class PublicPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        output = subprocess.run([sys.executable, "scripts/demo.py"], cwd=ROOT, check=True,
                                text=True, capture_output=True).stdout.strip()
        cls.path = ROOT / output.removeprefix("Demo capsule: ")
        cls.frozen = json.loads((ROOT / "demo/capsule.json").read_text())
        cls.capsule = json.loads(cls.path.with_suffix(".json").read_text())

    def test_schema_validation(self):
        self.assertEqual(check_capsule(self.capsule), [])

    def test_snapshot_is_reproducible(self):
        first, second = copy.deepcopy(self.capsule), copy.deepcopy(self.frozen)
        # The capsule records the precise Python patch version used to run the tests.
        self.assertTrue(first["tests"].pop("python").startswith("3.14."))
        self.assertTrue(second["tests"].pop("python").startswith("3.14."))
        self.assertEqual(first, second)

    def test_commit_and_source_identity(self):
        self.assertEqual(self.capsule["commit"]["source"]["name"], "demo-notes")
        self.assertEqual(self.capsule["commit"]["subject"], "Ignore blank notes and trim whitespace")
        self.assertEqual(self.capsule["commit"]["sha"], self.path.stem)
        self.assertFalse(self.capsule["commit"]["source"]["shallow"])

    def test_expected_files(self):
        self.assertEqual({q["path"] for q in self.capsule["commit"]["files"]},
                         {"notes.py", "tests/__init__.py", "tests/test_notes.py"})

    def test_real_unittest_evidence(self):
        t = self.capsule["tests"]
        self.assertEqual((t["status"], t["ran"], t["passed"], t["skipped"], t["failures"]),
                         ("OK", 3, 3, 0, 0))
        self.assertEqual(self.capsule["provenance"]["test_evidence"], "real")
        self.assertTrue(any("test_blank_lines_are_ignored" in record["test_id"] for record in t["records"]))

    def test_three_levels_and_refs(self):
        self.assertEqual([lv["level"] for lv in self.capsule["levels"]], ["L1", "L2", "L3"])
        for level in self.capsule["levels"]:
            self.assertTrue(level["sentences"])
            self.assertTrue(all(s["refs"] for s in level["sentences"]))

    def test_quiz_has_one_answer(self):
        quiz = self.capsule["quiz"]
        self.assertEqual(sum(c["id"] == quiz["answer"] for c in quiz["choices"]), 1)

    def test_svg_parses_and_matches_frozen_demo(self):
        svg = self.path.with_suffix(".svg")
        self.assertTrue(ET.parse(svg).getroot().tag.endswith("svg"))
        self.assertEqual(svg.read_bytes(), (ROOT / "demo/evidence.svg").read_bytes())

    def test_markdown_is_renderable(self):
        expected = render_markdown(self.capsule, "evidence.svg")
        frozen = (ROOT / "demo/capsule.md").read_text()
        # A different 3.14 patch may change only the recorded Python version.
        if self.capsule["tests"]["python"] != self.frozen["tests"]["python"]:
            frozen = frozen.replace(self.frozen["tests"]["python"], self.capsule["tests"]["python"])
        self.assertEqual(expected, frozen)

    def test_unstructured_test_log_is_refused(self):
        with self.assertRaises(EvidenceError):
            parse_unittest_result("Ran 3 tests\nOK\n", "demo.txt", "real")

    def test_failed_and_skipped_outcomes_stay_distinct(self):
        class Synthetic(unittest.TestCase):
            def test_pass(self):
                self.assertEqual(1, 1)

            def test_fail(self):
                self.assertEqual("expected", "observed")

            @unittest.skip("missing synthetic input")
            def test_skip(self):
                pass

        outcome = run(unittest.defaultTestLoader.loadTestsFromTestCase(Synthetic), io.StringIO(), ["synthetic"])
        observed = parse_unittest_result(json.dumps(outcome), "synthetic-results.json", "real")
        self.assertEqual((observed.status, observed.ran, observed.passed, observed.failures, observed.skipped),
                         ("FAILED", 3, 1, 1, 1))

    def test_missing_evidence_ref_is_reported(self):
        broken = copy.deepcopy(self.capsule)
        broken["levels"][0]["sentences"][0]["refs"] = []
        self.assertTrue(check_capsule(broken))


if __name__ == "__main__":
    unittest.main()
