"""Offline checks for resource packaging, safe output paths, PDF and Drive handoff."""

import base64
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import deliver
import drive_link
import offline
import pymupdf
from PIL import Image


class LocalFiles(unittest.TestCase):
    """Use a throwaway tree and synthetic reports."""

    def setUp(self) -> None:
        """Prepare an isolated report folder with an image."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.root / "report"
        self.base.mkdir()
        self.png = self.base / "A B.png"
        Image.new("RGB", (3, 2), "navy").save(self.png)

    def _page(self, main: str) -> str:
        """Package a minimal local input."""
        path = self.base / "draft.html"
        path.write_text(
            '<html><head><meta name="generator" content="md-report"></head><body><main>'
            + main
            + "</main></body></html>",
            encoding="utf-8",
        )
        return offline._bundle(path)

    def test_quoted_image_and_citation(self) -> None:
        """Preserve a user-initiated citation and embed a real relative image."""
        page = self._page(
            '<img src="A%20B.png"><a href="https://example.org/article">Source</a>'
        )
        self.assertIn(base64.b64encode(self.png.read_bytes()).decode(), page)
        self.assertIn('href="https://example.org/article"', page)
        self.assertIn("Content-Security-Policy", page)
        self.assertNotIn("A%20B.png", page)

    def test_missing_external_and_css(self) -> None:
        """Reject unsupported resources before opening any browser."""
        for markup in (
            '<img src="missing.png">',
            '<img src="https://example.org/chart.png">',
            '<img src="//example.org/p.png">',
            '<img srcset="local.png 1x">',
            '<script src="other.js"></script>',
            '<style>@import "external.css"</style>',
            "<svg><style>@font-face {src:url(https://example.org/font)}</style></svg>",
            '<svg><use href="remote.svg#thing"></use></svg>',
            '<link rel="stylesheet" href="file:///x.css">',
            '<img src="data:image/png;base64,AA==">',
        ):
            with self.subTest(markup=markup), self.assertRaises((ValueError, OSError)):
                self._page(markup)

    def test_nested_svg_font(self) -> None:
        """Catch dependencies a browser suppresses silently in an SVG image."""
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><style>@font-face{src:url("https://example.org/f.woff")}</style></svg>'
        (self.base / "bad.svg").write_bytes(svg)
        for ref in ["bad.svg", offline._data("image/svg+xml", svg)]:
            with self.assertRaises(ValueError):
                self._page(f'<img src="{ref}">')
        (self.base / "ok.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><path fill="url(#gradient)"/></svg>'
        )
        self.assertIn("data:image/svg+xml;base64", self._page('<img src="ok.svg">'))

    def test_outside_and_symlink(self) -> None:
        """Resolve paths before opening images."""
        outside = self.root / "outside.png"
        outside.write_bytes(self.png.read_bytes())
        (self.base / "escape.png").symlink_to(outside)
        for ref in [
            str(outside),
            outside.as_uri(),
            "../outside.png",
            "%2e%2e/outside.png",
            "escape.png",
        ]:
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                self._page(f'<img src="{ref}">')

    def test_destination_policy(self) -> None:
        """Refuse existing, linked or synced targets."""
        drive = self.root / "My Drive"
        drive.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(drive, target_is_directory=True)
        for out in [
            self.base,
            drive / "bundle",
            alias / "nested" / "bundle",
            Path.home() / "20_Notes" / "never-create",
        ]:
            with self.assertRaises(ValueError):
                deliver._destination(out)
        self.assertFalse((drive / "nested").exists())

    def test_missing_cache(self) -> None:
        """An unprepared host gets a setup hint without a network request."""
        offline._script.cache_clear()
        with (
            patch.object(offline, "CACHE", self.base),
            self.assertRaisesRegex(ValueError, "missing mathjax.*remote.md"),
        ):
            offline._script(next(iter(offline.PACKAGES)))

    def test_modified_library(self) -> None:
        """A mismatched archive must fail before unpacking."""
        url = next(iter(offline.PACKAGES))
        (self.base / offline.PACKAGES[url][0]).write_text("incomplete")
        offline._script.cache_clear()
        with (
            patch.object(offline, "CACHE", self.base),
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            offline._script(url)

    def test_pdf_checks(self) -> None:
        """Observe missing words and missing images independently."""
        path = self.base / "check.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((20, 20), "Short report")
            doc.save(path)
        self.assertEqual(
            deliver._pdf(path, {"text": "Short report", "images": []})["text_coverage"],
            1,
        )
        with self.assertRaisesRegex(ValueError, "text"):
            deliver._pdf(path, {"text": "Short report missing words", "images": []})
        with self.assertRaisesRegex(ValueError, "graphic"):
            deliver._pdf(path, {"text": "Short report", "images": [[3, 2]]})


class DriveChecks(unittest.TestCase):
    """Exercise fail-closed behavior with simulated provider responses."""

    def setUp(self) -> None:
        """Use a known timestamp and exact synthetic payload."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "report.pdf"
        data = b"synthetic"
        self.path.write_bytes(data)
        os.utime(self.path, (1704067200, 1704067200))
        self.file = {
            "name": self.path.name,
            "id": "item_a",
            "parents": ["parent"],
            "trashed": False,
            "size": str(len(data)),
            "sha256Checksum": hashlib.sha256(data).hexdigest(),
            "modifiedTime": "2024-01-01T00:00:00.000Z",
            "ownedByMe": True,
            "shared": False,
            "permissions": [{"role": "owner", "type": "user"}],
            "webViewLink": "https://drive.google.com/file/d/item_a/view?usp=drive_link",
        }

    def test_private_current(self) -> None:
        """Return the provider URL verbatim only on a complete match."""
        for link in [
            self.file["webViewLink"],
            "https://drive.google.com/open?id=item_a",
        ]:
            self.assertEqual(
                drive_link._check(
                    self.path, "parent", self.file | {"webViewLink": link}, "item_a"
                ),
                link,
            )

    def test_rebuilt_identical_bytes(self) -> None:
        """Fresh provider evidence can establish that an older upload is byte-identical."""
        previous = self.file | {"modifiedTime": "2023-12-31T23:59:59Z"}
        self.assertEqual(
            drive_link._check(self.path, "parent", previous), self.file["webViewLink"]
        )
        self.path.write_bytes(b"changed!!")
        with self.assertRaises(drive_link.Stale):
            drive_link._check(self.path, "parent", previous)

    def test_specific_failures(self) -> None:
        """Distinguish lookup failures and broader visibility without leaking URLs."""
        for code, reason in [(403, "permission denied"), (404, "file not found")]:
            with self.assertRaisesRegex(drive_link.Failed, reason):
                drive_link._check(self.path, "parent", {"error": {"code": code}})
        for kind, reason in [
            ("anyone", "anyone with the link"),
            ("group", "group"),
            ("user", "another user"),
            ("domain", "domain"),
        ]:
            permission = {"type": kind, "role": "reader", "allowFileDiscovery": False}
            shared = self.file | {
                "permissions": [*self.file["permissions"], permission],
                "shared": True,
            }
            with self.assertRaisesRegex(drive_link.NotPrivate, reason):
                drive_link._check(self.path, "parent", shared)

    def test_evidence_required(self) -> None:
        """No missing mandatory field may produce a link."""
        for key in self.file:
            with (
                self.subTest(key=key),
                self.assertRaises((ValueError, TypeError, AttributeError)),
            ):
                drive_link._check(
                    self.path,
                    "parent",
                    {k: v for k, v in self.file.items() if k != key},
                )

    def test_mismatch(self) -> None:
        """Exercise location, content, age and permissions failures."""
        for diff in [
            {"parents": ["different"]},
            {"name": "other.pdf"},
            {"size": "0"},
            {"sha256Checksum": "0" * 64},
            {"modifiedTime": "2023-12-31T23:59:59Z", "sha256Checksum": "a" * 64},
            {"modifiedTime": "2024-01-01T00:00:00"},
            {"ownedByMe": False},
            {"shared": True},
            {"trashed": True},
            {"permissions": []},
            {"nextPageToken": "more"},
            {"permissions": [{"type": "domain", "role": "owner"}]},
            {"permissions": [{"type": "user", "role": "reader"}]},
            {
                "permissions": [
                    *self.file["permissions"],
                    {"role": "reader", "type": "anyone"},
                ]
            },
            {
                "permissions": [
                    *self.file["permissions"],
                    {"role": "reader", "type": "user", "inherited": True},
                ]
            },
            {
                "permissions": [
                    {
                        "type": "user",
                        "role": "owner",
                        "permissionDetails": [{"inherited": True}],
                    }
                ]
            },
            {"webViewLink": "https://drive.google.com/file/d/other/view"},
            {"webViewLink": "https://drive.google.com.example.org/file/d/item_a/view"},
            {"webViewLink": "https://drive.google.com/open?id=item_a&id=other"},
            {"webViewLink": "http://drive.google.com/file/d/item_a/view"},
            {"id": "different"},
        ]:
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                drive_link._check(self.path, "parent", self.file | diff)
        with self.assertRaises(ValueError):
            drive_link._check(self.path, "parent", self.file, "other")

    def test_no_link_in_failure_output(self) -> None:
        """An unavailable provider and wrong permissions both give a local fallback."""
        metadata = self.path.with_suffix(".json")
        metadata.write_text(json.dumps(self.file | {"shared": True}))
        for extra in ([], ["--metadata", str(metadata)]):
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                patch.object(
                    sys,
                    "argv",
                    ["drive_link", str(self.path), "--parent", "parent", *extra],
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(drive_link.main(), 2)
            self.assertEqual(stdout.getvalue(), "")
            self.assertNotIn("https", stderr.getvalue())
            self.assertIn("Not private" if extra else "Unverified", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
