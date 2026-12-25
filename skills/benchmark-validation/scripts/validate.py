"""Grade a numerical comparison contract. Never execute the experiment or its inputs."""

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any


def _unique(items: list[tuple[str, Any]]) -> dict:
    """Reject ambiguous JSON objects."""
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError(f"duplicate key {name!r}")
        result[name] = value
    return result


def _number(value: Any) -> bool:
    """Accept only finite JSON numbers, excluding booleans."""
    return type(value) in (float, int) and math.isfinite(value)


def _valid(value: Any) -> bool:
    """Require explicit non-placeholder metadata, including nested parameters."""
    if isinstance(value, str):
        return value.strip().casefold() not in {
            "",
            "-",
            "none",
            "unknown",
            "todo",
            "n/a",
            "tbd",
            "?",
        }
    if isinstance(value, dict):
        return bool(value) and all(_valid(k) and _valid(v) for k, v in value.items())
    if isinstance(value, list):
        return bool(value) and all(_valid(v) for v in value)
    return isinstance(value, bool) or _number(value)


def _same(a: Any, b: Any) -> bool:
    """Compare parameter trees without equating flags and numeric values."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(v, w) for v, w in zip(a, b))
    return (type(a) is type(b) or (_number(a) and _number(b))) and a == b


def _key(value: str) -> str:
    """Normalize identities for duplicate detection."""
    return " ".join(value.casefold().split())


def _reference_kind(reference: dict) -> str:
    """Use explicitly classified fixed targets. Assume paired calculations otherwise."""
    if "kind" in reference:
        return reference["kind"]
    # Accept legacy contracts whose implementation is explicitly labeled.
    name = str(reference.get("implementation", ""))
    if re.match(r"^(?:analytic(?:al)?|closed[- ]form)\b", name, re.IGNORECASE):
        return "analytic"
    if re.match(r"^published (?:table|value)\b", name, re.IGNORECASE):
        return "published"
    return "paired"


def _refinement(case: dict, label: str, missing: list[str]) -> None:
    """Require supporting data for a claimed direct grid-refinement error estimate."""
    check = case.get("refinement")
    if "refinement" not in case and not re.search(
        r"\b(?:(?:resolution|grid|mesh)[ -](?:doubling|refinement)|doubling (?:the )?resolution)\b",
        str(case.get("basis", "")),
        re.IGNORECASE,
    ):
        return
    if (
        not isinstance(check, dict)
        or not all(_number(check.get(k)) for k in ("coarse", "fine", "max_shift"))
        or not isinstance(check.get("evidence"), str)
        or not _valid(check["evidence"])
    ):
        missing.append(
            f"{label}.refinement: convergence evidence required for the error estimate"
        )
        return
    shift = abs(check["coarse"] - check["fine"])
    if not _number(shift) or shift > check["max_shift"]:
        missing.append(
            f"{label}.refinement: observed shift {shift} exceeds the supported error estimate {check['max_shift']}"
        )


def _grade(doc: dict) -> dict:
    """Check provenance, matched setup, tolerances, observations and controls."""
    bad, missing, passed = [], [], []

    def require(obj: dict, name: str, kind: type, label: str) -> bool:
        """Record missing or ill-typed evidence separately from contradictions."""
        if not isinstance(obj.get(name), kind) or not _valid(obj[name]):
            missing.append(f"{label}.{name}")
            return False
        return True

    if not isinstance(doc, dict):
        raise TypeError("contract must be a JSON object")
    sides = ("reference", "candidate")
    pair = [doc.get(s) if isinstance(doc.get(s), dict) else {} for s in sides]
    reference_kind = _reference_kind(pair[0])
    if reference_kind not in ("paired", "analytic", "published"):
        missing.append("reference.kind (paired, analytic or published)")
    for field in (
        "implementation",
        "source",
        "definition",
        "units",
        "normalization",
        "parameters",
        "stopping_rule",
    ):
        kind = dict if field == "parameters" else str
        if not all(require(o, field, kind, s) for s, o in zip(sides, pair)):
            continue
        x, y = (o[field] for o in pair)
        if field in {"implementation", "source"}:
            if _key(x) == _key(y):
                bad.append(f"independence.{field}: identical {x!r}")
        elif field == "stopping_rule" and reference_kind != "paired":
            # A fixed target has no iterative stopping schedule to reproduce.
            continue
        elif not _same(x, y):
            bad.append(f"mismatch.{field}: reference {x!r}, candidate {y!r}")
    if doc.get("independent") is False:
        bad.append("independence: reference declared dependent")
    if doc.get("limitations"):
        missing.append(f"unresolved evidence: {doc['limitations']}")
    budget = doc.get("budget")
    if not isinstance(budget, dict):
        budget = {}
    for field in ("basis", "unit"):
        require(budget, field, str, "budget")
    if not _number(budget.get("limit")) or budget["limit"] <= 0:
        missing.append("budget.limit")
    if "used" in budget:
        used = budget["used"]
        if (
            not _number(used)
            or used < 0
            or (_number(budget.get("limit")) and used > budget["limit"])
        ):
            bad.append("budget.used: invalid or exceeds limit")

    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases:
        missing.append("cases")
        cases = []
    names, inputs, kinds = set(), {}, set()
    for i, case in enumerate(cases):
        label = f"cases[{i}]"
        if not isinstance(case, dict):
            missing.append(label)
            continue
        count = len(missing) + len(bad)
        for key in ("name", "input", "kind", "basis", "evidence"):
            require(case, key, str, label)
        name = case.get("name")
        if isinstance(name, str):
            label = f"{label} {name}"
            if _key(name) in names:
                bad.append(f"{label}: duplicate name")
            names.add(_key(name))
        kind = case.get("kind")
        if kind not in ("test", "positive", "negative"):
            missing.append(f"{label}.kind (test, positive or negative)")
            continue
        kinds.add(kind)
        if isinstance(case.get("input"), str):
            key = _key(case["input"])
            if key in inputs:
                bad.append(f"{label}.input: reused setup from {inputs[key]}")
            inputs[key] = name
        if (
            ("parameters" in case or "reference_parameters" in case)
            and all(
                require(case, p, dict, label)
                for p in ("parameters", "reference_parameters")
            )
            and kind != "negative"
            and not _same(case["parameters"], case["reference_parameters"])
        ):
            bad.append(f"{label}: mismatch.parameters")
        _refinement(case, label, missing)
        for field in ("expected", "observed", "atol", "uncertainty"):
            if type(case.get(field)) is float and not _number(case[field]):
                bad.append(f"{label}.{field}: nonfinite value {case[field]!r}")
            elif not _number(case.get(field)):
                missing.append(f"{label}.{field} must be finite")
        if count != len(missing) + len(bad):
            continue
        tol = case["atol"]
        if not 0 <= tol <= case["uncertainty"]:
            bad.append(f"{label}.atol: outside [0, {case['uncertainty']}]")
            continue
        error = abs(case["observed"] - case["expected"])
        if not _number(error):
            bad.append(f"{label}: nonfinite residual")
        elif (error <= tol) == (kind == "negative"):
            condition = ">" if kind == "negative" else "<="
            bad.append(
                f"{label} ({kind}): need |observed - expected| {condition} {tol}, got {error}"
            )
        else:
            passed.append(name)
    missing.extend(
        f"cases.{k}" for k in sorted({"test", "positive", "negative"} - kinds)
    )
    return {
        "verdict": "FAIL" if bad else "INSUFFICIENT" if missing else "PASS",
        "failed": bad,
        "missing": missing,
        "passed": passed,
        "total": len(cases),
    }


def main() -> int:
    """Grade one JSON file or stdin in the units declared by the experiment.

    Returns
    -------
    int
        0 for pass, 1 for a failed comparison, 2 for insufficient evidence.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", help="JSON file or - for stdin")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--verbose", action="store_true", help="List each passing check"
    )
    args = parser.parse_args()
    try:
        data = (
            sys.stdin.read()
            if args.contract == "-"
            else Path(args.contract).read_text(encoding="utf-8")
        )
        result = _grade(json.loads(data, object_pairs_hook=_unique))
    except (ValueError, OSError, OverflowError, TypeError) as exc:
        result = {
            "verdict": "INSUFFICIENT",
            "failed": [],
            "missing": [str(exc)],
            "passed": [],
            "total": 0,
        }
    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
    else:
        print(
            f"{result['verdict']} · {len(result['passed'])}/{result['total']} numerical checks passed"
        )
        for key in (
            ("failed", "missing", "passed") if args.verbose else ("failed", "missing")
        ):
            for item in result[key]:
                print(f"{key.upper()} {item}")
    return {"PASS": 0, "FAIL": 1, "INSUFFICIENT": 2}[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
