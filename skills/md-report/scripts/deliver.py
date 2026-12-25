"""Build a private offline report or a labeled two-image comparison. No uploads."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import offline
import pymupdf
import verify
from PIL import Image


def _destination(path: Path) -> Path:
    """Use a new local directory and check its actual parent, including symlinks."""
    out = path.expanduser().resolve()
    if out.is_relative_to((Path.home() / "20_Notes").resolve()) or any(
        part.casefold() in {"my drive", "google drive", "dropbox", "shared drives"}
        or part.casefold().startswith("onedrive")
        for part in out.parts
    ):
        raise ValueError("choose an unsynced folder outside the vault")
    if path.is_symlink() or out.exists():
        raise ValueError("delivery needs a new output directory")
    out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return out


def _words(text: str) -> Counter[str]:
    """Count normalized visible words, including repeated words and table cells."""
    return Counter(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def _pdf(path: Path, expected: dict) -> dict:
    """Check printed prose coverage and each graphic's actual presence and bounds."""
    with pymupdf.open(path) as pdf:
        if not len(pdf):
            raise ValueError("empty PDF")
        printed = _words("\n".join(page.get_text() for page in pdf))
        reference = _words(expected["text"])
        ratio = (printed & reference).total() / reference.total() if reference else 1.0
        if ratio < 0.95:
            raise ValueError(f"PDF retains only {ratio:.1%} of the report text")
        actual = Counter()
        for page in pdf:
            for image in page.get_image_info(xrefs=True):
                if image["xref"] and pymupdf.Pixmap(pdf, image["xref"]).is_unicolor:
                    raise ValueError("blank PDF graphic")
                if not page.rect.contains(pymupdf.Rect(image["bbox"])):
                    raise ValueError("clipped PDF figure")
                actual[(image["width"], image["height"])] += 1
        wanted = Counter(map(tuple, expected["images"]))
        if wanted - actual:
            raise ValueError("missing PDF graphic")
        return {
            "pages": len(pdf),
            "text_coverage": round(ratio, 4),
            "graphics": wanted.total(),
        }


def _render(**params: object) -> dict:
    """Use the same local Chrome as verify.py in offline contexts."""
    core = offline.CACHE / "node_modules" / "playwright-core"
    if not core.is_dir():
        raise ValueError("missing playwright-core, see remote.md for local setup")
    result = subprocess.run(
        ["node", str(Path(__file__).with_name("render.cjs"))],
        input=json.dumps({"chrome": verify.chrome_bin(), "core": str(core), **params}),
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip()[:1600] or "offline browser failed")
    return json.loads(result.stdout)


def _reports(args: argparse.Namespace, stage: Path) -> dict:
    """Run the built-in page audit and check accuracy against the supplied notes."""
    srcs, clash = verify.unique_sources(args.notes)
    if clash:
        raise ValueError("ambiguous source stems: " + ", ".join(clash))
    notes = {p.stem: p.read_text(encoding="utf-8") for p in srcs}
    page = args.page.resolve(strict=True)
    source = page.read_text(encoding="utf-8")
    (stage / "report.html").write_text(offline._bundle(page), encoding="utf-8")
    before = None
    if args.before:
        before = stage.parent / "before.html"
        before.write_text(
            offline._bundle(args.before.resolve(strict=True)), encoding="utf-8"
        )
    result = _render(
        dir=str(stage), before=str(before) if before else None, figure=args.figure
    )
    audit = result.pop("audit")
    problems = verify.check_accuracy(source, result.pop("dom"), audit, notes, args.copy)
    if problems:
        raise ValueError("\n".join(problems[:10]))
    for key in ("plots", "math", "figures"):
        if result["desktop"][key] != result["phone"][key]:
            raise ValueError("phone and desktop disagree on " + key)
    result["pdf"] = _pdf(stage / "report.pdf", result.pop("print"))
    return result


def _compare(args: argparse.Namespace, stage: Path) -> dict:
    """Compare two still images, excluding animation frames and external assets."""
    images = []
    dates = []
    for path in (args.before, args.after):
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            raise ValueError("use PNG or JPEG stills for comparison")
        data = offline._image(path.read_bytes(), False)
        with Image.open(path) as img:
            if img.format not in {"PNG", "JPEG"} or getattr(img, "is_animated", False):
                raise ValueError("use PNG or JPEG stills for comparison")
        images.append(data)
        dates.append(
            datetime.fromtimestamp(path.stat().st_mtime, UTC).date().isoformat()
        )
    return _render(dir=str(stage), images=images, dates=dates)


def _deliver(args: argparse.Namespace) -> dict:
    """Move only complete, checked outputs into a new destination."""
    out = _destination(args.out)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "files"
        stage.mkdir(mode=0o700)
        result = (_compare if args.mode == "compare" else _reports)(args, stage)
        files = {p.name: p.stat().st_size for p in stage.iterdir()}
        for name, size in files.items():
            if not 0 < size < offline.LIMIT:
                raise ValueError(
                    f"empty or oversized file {name}, keep each below 10 MB"
                )
        if out.exists():
            raise ValueError("destination changed while rendering")
        stage.rename(out)
    return {"directory": str(out), "bytes": files, **result}


def main() -> int:
    """Create local deliverables without touching the original report or notes.

    Returns
    -------
    int
        Zero for a checked delivery, two when any validation step fails.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    report = commands.add_parser("build", help="package a trusted md-report page")
    report.add_argument("page", type=Path)
    report.add_argument("notes", nargs="+", help="all source Markdown notes")
    report.add_argument(
        "--copy", action="store_true", help="require reading-copy accuracy"
    )
    report.add_argument(
        "--before", type=Path, help="previous md-report page for comparison"
    )
    report.add_argument("--figure", type=int, help="one-based index in both reports")
    pair = commands.add_parser("compare", help="compare two PNG or JPEG stills")
    pair.add_argument("before", type=Path)
    pair.add_argument("after", type=Path)
    for command in (report, pair):
        command.add_argument(
            "--out", type=Path, required=True, help="new unsynced directory"
        )
    args = parser.parse_args()
    if args.mode == "build" and (
        bool(args.before) != (args.figure is not None)
        or (args.figure is not None and args.figure < 1)
    ):
        parser.error("supply both --before and a positive --figure or neither")
    try:
        print(json.dumps(_deliver(args), indent=2, ensure_ascii=False))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
