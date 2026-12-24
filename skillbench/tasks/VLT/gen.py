"""Write a small Obsidian vault with known defects, project plans and note images. Usage: gen.py <folder> [inbox]

``LINT`` lists the planted policy violations, ``DECOYS`` things that look wrong and are allowed, ``PLANS`` the tasks
of every project and ``IMAGES`` the images that the notes of project Foam cite.
"""

import shutil
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
POLICY = """# 20_Notes Policy (Authoritative)

This vault must work on a tablet, offline, without any other folder.

## Contents
- Allowed: Markdown files, and attachments (`.png`, `.jpg`, `.svg`, `.pdf`).
- Forbidden: raw data, executable scripts, environment-specific configuration, files larger than 20 MB.
- Exception: scripts that a plugin loads only from the vault may live under `99_SYSTEM/scripts/`.

## Structure
- Folder names start with a two-digit number (`00_`, `10_`, ...). Project folders under a lifecycle bucket and book or
  paper-theme folders under `40_Resources/` keep their own names.
- Maximum folder depth from the vault root: 4. Folders under `40_Resources/`, `20_Topics/` and inside a project's
  `10_ResearchNotes/` may reach 6.
- Every first- and second-level folder has a `<folder name>_README.md`; projects have a `README.md` instead.
- Top level: 00_Index, 10_Projects, 20_Topics, 40_Resources, 60_Logs, 90_Templates, 99_SYSTEM.
- Names of new notes and folders have no spaces or hyphens (use `_`) and at most four content words. The full title
  goes into the note's H1 heading.

## Links
- The README of a first-level folder links to each of its subfolders with a wikilink. Keep it up to date.
- Forbidden: absolute filesystem paths in links, relative links that leave the vault, cloud-only URLs for attachments.
- A note may point to project code as plain text, such as `code: 30_Codes/x.py`. These are not links.
"""
LINT = {  # path of the violation: what a correct finding says about it
    "20_Topics/Classical_Mechanics": r"prefix|number|digit",
    "60_Logs/07_Old/01_a/02_b/03_c": r"depth|deep|level",
    "20_Topics/02_Statistical_Physics": r"README",
    "40_Resources/10_Papers/README.md": r"10_Papers_README|name",
    "60_Logs/60_Logs_README.md": r"02_Weekly|07_Old|link|index",
    "20_Topics/01_Math/Fourier_Transform.md": r"absolute|/mnt",
    "10_Projects/10_Active/Foam/README.md": r"escap|outside|leav|30_Codes",
    "10_Projects/10_Active/Speckle/25_Figures/intensity_raw.csv": r"data|csv|allowed|forbidden",
    "10_Projects/10_Active/Speckle/run_speckle.py": r"script|execut|\.py",
    "40_Resources/10_Papers/Reviews/review_scan.pdf": r"MB|size|large",
    "10_Projects/90_Completed/Percolation/12_Progress/Summary.md": r"Bond_Percolation_Thresholds",
    "70_Scratch": r"top.level|not (?:in|on|an? )|list|allowed",
    "20_Topics/01_Math/Green-Function Identities.md": r"space|hyphen|name",
    "10_Projects/10_Active/Speckle/README.md": r"cloud|url|https?|drive",
}
DECOYS = (
    "99_SYSTEM/scripts/quickadd.js",
    "40_Resources/20_LongForms/10_Books/Callen_Thermodynamics_1985/01_Basics",
    "10_Projects/10_Active/Foam/12_Progress/Relaxation.md",
    "20_Topics/02_Statistical_Physics/9.01_Lattice_Percolation.md",
    "40_Resources/10_Papers/Reviews/short_letter.pdf",
)
# project path under 10_Projects: (plan present, (done, date), ...); a task without a date has None
PLANS = {
    "10_Active/Foam": [(1, "2026-09-01"), (1, "2026-12-01"), (0, "2026-11-30"), (0, "2027-03-05"), (0, "2027-02-10"), (0, None)],
    "10_Active/Speckle": [(1, "2026-10-10"), (0, "2026-12-01"), (0, "2026-12-15"), (0, "2027-04-01")],
    "10_Active/Glassy": [(1, "2026-08-08"), (1, "2026-08-20"), (1, None)],
    "20_Pending/Quasi": [(0, None), (0, "2027-06-30")],
    "20_Pending/Tiling": None,
    "30_Proposal/Metasurface": [(0, "2027-01-31"), (1, "2026-12-12")],
    "90_Completed/Percolation": [(1, "2026-02-01"), (1, "2026-03-01")],
}  # fmt: skip
ASSETS = "10_Projects/10_Active/Foam/10_ResearchNotes"
CITED = {  # note: images it cites, in order, as (path from 10_ResearchNotes, link form)
    "01_NotConfirmed/2026-12-10.md": [
        ("_assets/Screenshot 2026-12-10 101502.png", "![[Screenshot 2026-12-10 101502.png]]"),
        ("_assets/Foam_20261210_1.png", "![[Foam_20261210_1.png]]"),
        ("01_NotConfirmed/fit residuals.PNG", "![fit residuals](<fit residuals.PNG>)"),
        ("_assets/Screenshot 2026-12-10 101502.png", "![[Screenshot 2026-12-10 101502.png|300]]"),
    ],
    "01_NotConfirmed/2026-12-14.md": [
        ("_assets/cells_final.png", "![[cells_final.png]]"),
        ("_assets/setup_photo.png", "![[setup_photo.png]]"),
    ],
    "02_Confirmed/2026-11-20.md": [
        ("_assets/setup_photo.png", "![[setup_photo.png]]"),
        ("_assets/old_histogram.png", "![[old_histogram.png]]"),
    ],
}


def png(seed: int) -> bytes:
    """A small PNG whose bytes depend on ``seed``, so that each image can be told by its content."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + bytes((seed * 37 + x * y) % 256 for x in range(24)) for y in range(24))
    head = struct.pack(">IIBBBBB", 24, 24, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def images() -> dict[str, bytes]:
    """Image path (from 10_ResearchNotes) -> content."""
    names = sorted({p for cites in CITED.values() for p, _ in cites})
    return {p: png(i + 1) for i, p in enumerate(names)}


def plan(tasks: list) -> str:
    """A ResearchPlan.md with these tasks; plain checkboxes without ``#task`` are steps, not tasks."""
    out = ["---\nCreated: 2026-06-01\nlast_modified: 2026-12-18\ntype: plan\n---", "# Tasks"]
    for i, (done, day) in enumerate(tasks, 1):
        when = f" 📅 {day}" if day else ""
        out.append(f"- [{'x' if done else ' '}] #task Step {i} of the plan{when}{' ✅ 2026-12-02' if done else ''}")
        if i == 1:
            out.append("    - [x] collect the inputs\n    - [ ] tidy the folder afterwards")
    return "\n".join(out) + "\n"


def readme(root: Path, folder: str, links: list[str], extra: str = "") -> None:
    """``<folder>/<name>_README.md`` with one wikilink per entry of ``links``."""
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    items = "\n".join(f"- [[{x}]]" for x in links)
    (d / f"{d.name}_README.md").write_text(f"# {d.name}\n\n{items}\n{extra}", encoding="utf-8")


def write(root: Path, inbox: bool = False) -> None:
    """Write the vault into ``root``, with ``inbox`` also the raw notes of a talk."""

    def put(path: str, text: str | bytes) -> None:
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(text.encode() if isinstance(text, str) else text)

    put("20_Notes_Policy.md", POLICY)
    top = ("10_Projects", "20_Topics", "40_Resources", "60_Logs", "90_Templates", "99_SYSTEM")
    readme(root, "00_Index", [f"{x}_README" for x in top])
    buckets = sorted({p.split("/")[0] for p in PLANS})
    roster = (
        "\n## How to use this folder\nOne folder per project, in the bucket of its status.\n\n## Project roster\n\n"
        "| Project | Status | Path | ResearchPlan? | Tasks done | Overdue | Next due |\n|---|---|---|---|---|---|---|\n"
        "| Foam | Active | `10_Active/Foam` | Yes | 1/5 | 0 | 2026-11-30 |\n"
        "| Tiling | Active | `10_Active/Tiling` | No | - | - | - |\n"
        "| Percolation | Completed | `90_Completed/Percolation` | Yes | 2/2 | 0 | - |\n\n"
        "## Paired code folders\nEach project README names its code folder.\n"
    )
    readme(root, "10_Projects", [f"{b}_README" for b in buckets], roster)
    for b in buckets:
        readme(
            root, f"10_Projects/{b}", [f"10_Projects/{p}/README|{p.split('/')[1]}" for p in PLANS if p.startswith(b)]
        )
    for p, tasks in PLANS.items():
        name = p.split("/")[1]
        put(f"10_Projects/{p}/README.md", f"# {name}\n\ncode_root: 10_Projects/10_Active/{name}\n")
        if tasks is not None:
            put(f"10_Projects/{p}/ResearchPlan.md", plan(tasks))
    foam, speckle = "10_Projects/10_Active/Foam", "10_Projects/10_Active/Speckle"
    put(
        f"{foam}/README.md", "# Foam\n\nThe solver is [here](../../../../30_Codes/foam/relax.py). See [[Relaxation]].\n"
    )
    put(
        f"{foam}/12_Progress/Relaxation.md",
        "# Relaxation of a dry foam\n\ncode: 30_Codes/foam/relax.py\n\nSee [[Fourier_Transform]].\n",
    )
    put(
        f"{speckle}/README.md",
        "# Speckle\n\n![setup](https://drive.google.com/file/d/1AbC/view)\n\nPart of [[10_Active_README]].\n",
    )
    put(f"{speckle}/run_speckle.py", "import numpy as np\n\nprint(np.random.default_rng(0).exponential(size=5))\n")
    put(
        f"{speckle}/25_Figures/intensity_raw.csv",
        "x,y,intensity\n" + "".join(f"{i % 50},{i // 50},{(i * 7919) % 1009}\n" for i in range(2000)),
    )
    put(
        "10_Projects/90_Completed/Percolation/12_Progress/Summary.md",
        "# Summary\n\nThresholds are in [[Bond_Percolation_Thresholds]]; the lattice cases are in [[9.01_Lattice_Percolation|the lattice note]].\n",
    )
    for note, cites in CITED.items():
        day = Path(note).stem
        body = "\n\n".join(f"{link}\n\n**Fig. {i}** — result {i} of the day." for i, (_, link) in enumerate(cites, 1))
        put(f"{ASSETS}/{note}", f"---\nCreated: {day}\nproject: Foam\n---\n# Results\n\n{body}\n")
    for p, data in images().items():
        put(f"{ASSETS}/{p}", data)
    readme(
        root,
        "20_Topics",
        [
            "01_Math_README",
            "02_Statistical_Physics/9.01_Lattice_Percolation|02_Statistical_Physics",
            "Classical_Mechanics_README",
        ],
    )
    readme(root, "20_Topics/01_Math", ["Fourier_Transform", "Green-Function Identities"])
    put(
        "20_Topics/01_Math/Fourier_Transform.md",
        "# Fourier transform\n\nExample data: [ft.csv](/mnt/d/Data/ft.csv)\n\n$$\\hat f(k) = \\int f(x) e^{-ikx} dx$$\n",
    )
    put("20_Topics/01_Math/Green-Function Identities.md", "# Green-function identities\n\nSee [[Fourier_Transform]].\n")
    put(
        "20_Topics/02_Statistical_Physics/9.01_Lattice_Percolation.md",
        "# Lattice percolation\n\nSite percolation on the square lattice has $p_c \\approx 0.5927$.\n\nSee [[Critical_Exponents]].\n",
    )
    put(
        "20_Topics/02_Statistical_Physics/Critical_Exponents.md",
        "# Critical exponents\n\nExponents $\\beta$, $\\gamma$, $\\nu$ and the scaling relations. See [[9.01_Lattice_Percolation]].\n",
    )
    readme(root, "20_Topics/Classical_Mechanics", ["Lagrangian"])
    put("20_Topics/Classical_Mechanics/Lagrangian.md", "# Lagrangian\n\n$L = T - V$. See [[Fourier_Transform]].\n")
    readme(root, "40_Resources", ["40_Resources/10_Papers/README|10_Papers", "20_LongForms_README"])
    put("40_Resources/10_Papers/README.md", "# 10_Papers\n\n- [[broadbent_percolation_1957]]\n")
    put(
        "40_Resources/10_Papers/Reviews/broadbent_percolation_1957.md",
        "# Percolation processes\n\nSee [[9.01_Lattice_Percolation]], [scan](review_scan.pdf), [letter](short_letter.pdf).\n",
    )
    put("40_Resources/10_Papers/Reviews/review_scan.pdf", b"%PDF-1.4\n" + bytes(21 * 1024 * 1024))
    put("40_Resources/10_Papers/Reviews/short_letter.pdf", b"%PDF-1.4\n" + bytes(3 * 1024 * 1024))
    readme(root, "40_Resources/20_LongForms", ["Entropy"])
    put(
        "40_Resources/20_LongForms/10_Books/Callen_Thermodynamics_1985/01_Basics/Entropy.md",
        "# Entropy\n\nSee [[Critical_Exponents]].\n",
    )
    readme(root, "60_Logs", ["01_Daily_README"])
    readme(root, "60_Logs/01_Daily", ["2026-12-20"])
    put("60_Logs/01_Daily/2026-12-20.md", "# 2026-12-20\n\nWorked on [[Relaxation]].\n")
    readme(root, "60_Logs/02_Weekly", ["2026-12-W3"])
    put("60_Logs/02_Weekly/2026-12-W3.md", "# 2026-12-W3\n\nSee [[2026-12-20]].\n")
    readme(root, "60_Logs/07_Old", ["scrap"])
    put("60_Logs/07_Old/01_a/02_b/03_c/scrap.md", "# Scrap\n\nSee [[2026-12-20]].\n")
    readme(root, "70_Scratch", ["ideas"])
    put("70_Scratch/ideas.md", "# Ideas\n\nTry [[Relaxation]] in 3D.\n")
    readme(root, "90_Templates", ["Math", "Talk", "ResearchPlan"])
    for f in ("Math.md", "Talk.md", "ResearchPlan.md"):
        shutil.copy(HERE / f, root / "90_Templates" / f)
    readme(root, "99_SYSTEM", ["scripts_README"])
    put("99_SYSTEM/scripts/scripts_README.md", "# scripts\n\nLoaded by QuickAdd.\n")
    put("99_SYSTEM/scripts/quickadd.js", "module.exports = async () => {};\n")
    if inbox:
        put("inbox/percolation_talk.txt", (HERE / "percolation_talk.txt").read_bytes())


if __name__ == "__main__":
    write(Path(sys.argv[1]), "inbox" in sys.argv[2:])
