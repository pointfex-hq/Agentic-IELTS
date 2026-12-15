"""Regression cases for the documentation link checker."""

import tempfile
import unittest
from pathlib import Path

from scripts.check_markdown_links import broken_links


class MarkdownLinksTest(unittest.TestCase):
    def test_local_missing_encoded_and_ignored_targets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a b.md").write_text("# Exists", encoding="utf-8")
            source = root / "README.md"
            source.write_text(
                "[ok](a%20b.md#heading) [bad](missing.md) "
                "[web](https://example.com) [anchor](#here)\n"
                "`[code](absent.md)`\n```bash\n[x](absent.md)\n```\n",
                encoding="utf-8",
            )
            self.assertEqual(broken_links(source, root), ["README.md: missing missing.md"])

    def test_nested_and_root_relative_targets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs").mkdir()
            (root / "README.md").touch()
            source = root / "docs" / "guide.md"
            source.write_text("[a](../README.md) ![b](/README.md)", encoding="utf-8")
            self.assertEqual(broken_links(source, root), [])
