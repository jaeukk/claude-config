#!/usr/bin/env python3
"""Resolve one multiagent backend or native agy tier without starting a worker."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

POLICY = Path(__file__).with_name("backends.yaml")


def resolve(backend: str, policy: Path = POLICY) -> str:
    """Return a single model ID from the policy beside this script.

    Parameters
    ----------
    backend : str
        A registered backend, or agy-<tier> for a native Gemini worker.
    policy : Path
        JSON-formatted policy file. No other installation is consulted.

    Returns
    -------
    str
        The configured ID. A missing or inconsistent mapping is an error.
    """
    try:
        data = json.loads(policy.read_text(encoding="utf-8"))
        family, _, tier = backend.partition("-")
        if family == "agy":
            entry = data["native_tiers"]["agy"]
            if entry["family"] != "gemini":
                raise ValueError("expected the native Gemini family")
            model = entry["models"][tier]
        else:
            entry = data["backends"][backend]
            host = {"codex": "codex", "claude": "claude-code"}[family]
            if entry["family"] != family or entry["host"] != host:
                raise ValueError("backend family or host mismatch")
            model = entry["model"]
            if family == "claude":
                team = backend.endswith("-team")
                if entry["account"] != ("team" if team else "private"):
                    raise ValueError("Claude account mismatch")
                if team and "fable" in str(model).lower():
                    raise ValueError("Fable is forbidden on the team account")
        if (
            model == "inherit"
            or not isinstance(model, str)
            or not re.fullmatch(
                r"[A-Za-z0-9](?:[A-Za-z0-9_.:/-]*[A-Za-z0-9_-])?", model
            )
        ):
            raise ValueError("expected a nonempty model ID")
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ValueError(f"Cannot resolve {backend!r} in {policy}: {error}") from error
    return model


def main() -> None:
    """Print the resolved model to standard output.

    Raises
    ------
    SystemExit
        The backend or policy is invalid. No model ID is printed on failure.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", help="e.g. codex-fast, claude-mid-team, agy-core")
    args = parser.parse_args()
    try:
        print(resolve(args.backend))
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
