"""Mutation checks on synthetic area evidence."""

import json
import unittest
from pathlib import Path

from validate import _grade, _unique


class EvidenceTests(unittest.TestCase):
    """Require a reason for every rejection."""

    def setUp(self):
        self.doc = json.loads(
            (
                Path(__file__).resolve().parents[1] / "references/example.json"
            ).read_text()
        )

    def test_known_case(self):
        self.assertEqual(_grade(self.doc)["verdict"], "PASS")

    def test_faults(self):
        faults = [
            ("candidate", "units", "m^2", "mismatch.units"),
            ("candidate", "normalization", "per site", "mismatch.normalization"),
            ("candidate", "parameters", {"dimension": 3}, "mismatch.parameters"),
            ("candidate", "definition", "perimeter", "mismatch.definition"),
            ("candidate", "implementation", "Analytic  square area", "independence"),
            ("reference", "source", self.doc["candidate"]["source"], "independence"),
            ("candidate", "stopping_rule", "", "stopping_rule"),
            ("budget", "used", 4, "budget.used"),
            (0, "atol", 1, "atol"),
            (0, "observed", 8, "area"),
            (0, "expected", float("nan"), "expected"),
            (0, "observed", True, "observed"),
            (0, "basis", "", "basis"),
            (0, "evidence", "", "evidence"),
            (1, "input", "side 3 cm", "reused"),
            (2, "observed", 4, "negative"),
        ]
        for section, field, value, reason in faults:
            with self.subTest(field=field, section=section):
                obj = (
                    self.doc[section]
                    if isinstance(section, str)
                    else self.doc["cases"][section]
                )
                old = obj[field]
                obj[field] = value
                verdict = _grade(self.doc)
                self.assertNotEqual(verdict["verdict"], "PASS")
                self.assertIn(reason, str(verdict["failed"] + verdict["missing"]))
                obj[field] = old

    def test_reference_types(self):
        self.doc["reference"]["stopping_rule"] = "closed form"
        self.doc["candidate"]["stopping_rule"] = "grid spacing below 0.01"
        self.assertEqual(_grade(self.doc)["verdict"], "PASS")
        self.doc["reference"]["kind"] = "paired"
        self.assertIn("mismatch.stopping_rule", str(_grade(self.doc)["failed"]))
        self.doc["reference"]["kind"] = "unsupported"
        self.assertEqual(_grade(self.doc)["verdict"], "INSUFFICIENT")
        self.doc["reference"]["kind"] = "published"
        self.assertEqual(_grade(self.doc)["verdict"], "PASS")

    def test_negative_setup_and_finiteness(self):
        case = self.doc["cases"][2]
        case.update(parameters={"faces": 1}, reference_parameters={"faces": 2})
        self.assertEqual(_grade(self.doc)["verdict"], "PASS")
        for number in (float("nan"), float("inf"), float("-inf")):
            case["observed"] = number
            result = _grade(self.doc)
            self.assertIn("nonfinite", str(result["failed"]))
            self.assertNotIn(case["name"], result["passed"])

    def test_convergence(self):
        case = self.doc["cases"][0]
        case.update(basis="mesh refinement")
        self.assertIn("convergence", str(_grade(self.doc)["missing"]))
        case["refinement"] = {
            "coarse": 9,
            "fine": 10,
            "max_shift": 0,
            "evidence": "exact area on 4 and 8 subdivisions",
        }
        self.assertIn("observed shift", str(_grade(self.doc)["missing"]))
        case["refinement"]["fine"] = 9
        self.assertEqual(_grade(self.doc)["verdict"], "PASS")

    def test_missing_control(self):
        self.doc["cases"].pop()
        self.assertIn("cases.negative", _grade(self.doc)["missing"])

    def test_different_case_setup(self):
        self.doc["cases"][0].update(parameters={"n": 3}, reference_parameters={"n": 2})
        self.assertIn("mismatch.parameters", str(_grade(self.doc)["failed"]))

    def test_missing_contract(self):
        self.assertEqual(_grade({})["verdict"], "INSUFFICIENT")
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=_unique)


if __name__ == "__main__":
    unittest.main()
