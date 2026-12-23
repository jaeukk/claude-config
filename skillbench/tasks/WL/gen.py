"""Write papers/: paper notes with planted remarks on reproduction attempts. Usage: gen.py <folder> [n papers]

The notes are copies of the owner's own (``~/.cache/skillbench/wl-src``, not in the repository). Each planted remark
is a separate paragraph somewhere in the body; a later one can correct an earlier one. ``truth(n)`` gives the answers.
"""

import random
import re
import sys
from pathlib import Path

SRC = Path.home() / ".cache/skillbench/wl-src"
# (status, person, final deviation in %, remarks in the order they appear in the note)
CASES = [
    ("confirmed", "Minseo", 1, ["Minseo coded this up in March and came out 9% low.", "The 9% from March was a missing factor in the window volume. After the repair the difference is 1%, within the scatter."]),
    ("none", "-", None, ["Somebody should try the main figure at a second density one day; nobody has started."]),
    ("contradicted", "Aylin", 14, ["Aylin gets values 14% above the printed ones, for every seed and both box shapes. The authors confirmed by mail that she uses the same definitions, so the gap stands."]),
    ("unfinished", "Tomas", None, ["Tomas has the smallest system done and it looks fine so far; the other sizes are queued."]),
    ("contradicted", "Jiho", 6, ["At first Jiho's curve fell right on top of theirs.", "Jiho found that the first comparison had read the authors' own data file twice. With his own data the curve sits 6% lower at all wavenumbers, and a longer run did not move it."]),
    ("confirmed", "Renata", 2, ["Renata's independent code lands 2% from the tabulated constant, inside both error bars."]),
    ("none", "-", None, []),
    ("unfinished", "Aylin", None, ["Aylin saw 11% too much weight at the origin.", "The 11% is withdrawn: her box was too small to say anything. The large box is still running."]),
    ("contradicted", "Minseo", 22, ["Minseo cannot recover the prefactor: his is 22% smaller, and halving the step size changes nothing."]),
    ("none", "-", None, ["Jiho checked the algebra of this section by hand and found one harmless sign typo. No numbers were run."]),
    ("confirmed", "Tomas", 3, ["Tomas ran their protocol on our cluster. He is 3% off, inside the finite-size uncertainty, so his result agrees with theirs."]),
    ("contradicted", "Renata", 8, ["With 200 samples Renata was 3% away, close enough.", "With 5,000 samples Renata's error bar shrank and her mean settled 8% away, more than ten standard errors. We should not quote this constant."]),
]  # fmt: skip


def truth(n: int) -> dict[str, tuple[str, str, int | None]]:
    """File name -> (status, person, deviation) for the first n papers."""
    names = sorted(p.name for p in SRC.glob("*.md"))
    random.Random(8).shuffle(names)
    # the second dozen repeats the cases in another order
    order = list(range(len(CASES))) + random.Random(3).sample(range(len(CASES)), len(CASES))
    return {f: CASES[order[i]][:3] for i, f in enumerate(names[:n])}


def write(folder: Path, n: int) -> None:
    """Write the first n papers with their remarks at random paragraph breaks outside equations and lists."""
    names = list(truth(n))
    order = list(range(len(CASES))) + random.Random(3).sample(range(len(CASES)), len(CASES))
    out = folder / "papers"
    out.mkdir()
    for i, name in enumerate(names):
        text = re.sub(r"\A---\n.*?\n---\n", "", (SRC / name).read_text(encoding="utf-8"), flags=re.DOTALL)
        paras = text.split("\n\n")
        free = [k for k, p in enumerate(paras) if k > 5 and len(p) > 80 and "$$" not in p and "|" not in p]
        at = sorted(random.Random(i).sample(free, len(CASES[order[i]][3])))
        for k, remark in reversed(list(zip(at, CASES[order[i]][3], strict=True))):
            paras.insert(k + 1, remark)
        (out / name).write_text("\n\n".join(paras), encoding="utf-8")


if __name__ == "__main__":
    write(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 24)
