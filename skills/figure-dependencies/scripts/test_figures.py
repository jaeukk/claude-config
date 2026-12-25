"""Small dependency graph with an interpolation edge and two manuscript figures."""

import json
import tempfile
import unittest
from pathlib import Path

from figures import _diff, _load, _snapshot


class FigureTests(unittest.TestCase):
    """Use only synthetic inputs, without running a notebook, TeX or Poppler."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        for path in ("paper", "draft", "20_Data"):
            (self.root / path).mkdir()
        for name in ("main.pdf", "sample.pdf"):
            for sub in ("draft", "paper"):
                (self.root / sub / name).write_bytes(b"fixture")
        self.tex = self.root / "paper/paper.tex"
        self.tex.write_text(r"""\begin{figure}
  % src: plot.ipynb and tables.json
  \includegraphics[width=\textwidth]{main.pdf}
  \caption{A 50\% increase.}\label{fig:main}
\end{figure}
% \includegraphics{ignored.pdf}

Measured at the same temperature.
See Fig.~\ref{fig:main}. % \ref{fig:other}

\begin{figure*}
  \includegraphics{sample.pdf}
  \caption{Interpolated values.}\label{fig:sample}
\end{figure*}
""")
        self.table = self.root / "20_Data/values.txt"
        self.table.write_text("0 0\n1 2\n2 4\n3 8\n")
        self.config = {
            "paper": "paper/paper.tex",
            "notebook": "plot.ipynb",
            "catalog": "tables.json",
            "draft": "draft",
            "cell_order": ["a", "b"],
            "groups": {
                "all": {"cells": ["a"], "sections": ["curve"]},
                "selected": {"cells": ["b"], "samples": {"curve": [1.25]}},
            },
            "figures": {
                "fig:main": {
                    "file": "main.pdf",
                    "groups": ["all"],
                    "source_comment": True,
                },
                "fig:sample": {"file": "sample.pdf", "groups": ["selected"]},
            },
        }
        (self.root / "tables.json").write_text(
            json.dumps({"curve": {"path": "./20_Data/values.txt", "cols": [0, 1]}})
        )
        self.notebook = self.root / "plot.ipynb"
        self.notebook.write_text(
            json.dumps(
                {
                    "cells": [
                        {"cell_type": "code", "id": key, "source": [key]}
                        for key in "ab"
                    ]
                }
            )
        )
        self.before = _snapshot(self.config, self.root)

    def changed(self):
        """Return the precise set of labels marked for review."""
        return {
            row["label"]
            for row in _diff(self.before, _snapshot(self.config, self.root))
        }

    def test_samples(self):
        self.assertFalse(self.changed())
        self.table.write_text("0 1\n1 2\n2 4\n3 8\n")
        self.assertEqual(self.changed(), {"fig:main"})
        self.table.write_text("0 1\n1 3\n2 4\n3 8\n")
        self.assertEqual(self.changed(), set(self.config["figures"]))
        self.table.write_text("0 1\n1 3\n1 4\n3 8\n")
        with self.assertRaisesRegex(ValueError, "duplicated"):
            self.changed()

    def test_citing_text(self):
        b = self.before["figures"]["fig:main"]
        self.assertEqual(b["sources"], [2])
        self.assertEqual(b["passages"][0][:2], [8, 9])
        self.assertFalse(self.before["figures"]["fig:sample"]["passages"])
        self.tex.write_text(self.tex.read_text().replace("same", "lower"))
        self.assertEqual(self.changed(), {"fig:main"})
        self.tex.write_text(self.tex.read_text().replace("tables.json", "wrong.json"))
        with self.assertRaisesRegex(ValueError, "source comment"):
            self.changed()

    def test_source_only(self):
        data = _load(self.notebook)
        data["cells"][0]["outputs"] = [{"text": "noise"}]
        self.notebook.write_text(json.dumps(data))
        self.assertFalse(self.changed())
        data["cells"][1]["source"] = "a different curve"
        self.notebook.write_text(json.dumps(data))
        self.assertEqual(self.changed(), {"fig:sample"})
        data["cells"].reverse()
        self.notebook.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "order"):
            self.changed()

    def test_inventory(self):
        (self.root / "draft/main.pdf").write_bytes(b"revision")
        self.assertEqual(self.changed(), {"fig:main"})
        self.config["figures"]["fig:other"] = self.config["figures"].pop("fig:main")
        with self.assertRaisesRegex(ValueError, "inventory"):
            self.changed()

    def test_missing_or_invalid(self):
        self.table.unlink()
        with self.assertRaises(FileNotFoundError):
            self.changed()
        self.notebook.write_text('{"cells":[],"cells":[]}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.changed()


if __name__ == "__main__":
    unittest.main()
