import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from doc_builder.commands.push import create_doc_archive


class DocArchiveTest(unittest.TestCase):
    def test_failed_build_leaves_previous_archive_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "example"
            root.mkdir()
            output = root / "main.zip"
            (root / "page.html").write_bytes(b"page")
            create_doc_archive(root, output)
            previous = output.read_bytes()
            with patch("doc_builder.commands.push.shutil.copyfileobj", side_effect=OSError("copy failed")):
                with self.assertRaisesRegex(OSError, "copy failed"):
                    create_doc_archive(root, output)
            self.assertEqual(output.read_bytes(), previous)

    def test_rebuild_matches_across_directories_and_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            builds = []
            for index, languages in enumerate([["en", "fr"], ["fr", "en"]]):
                root = Path(tmp) / str(index) / "example"
                output = root / "main.zip"
                for language in languages:
                    folder = root / "main" / language
                    folder.mkdir(parents=True)
                    page = folder / "café.html"
                    page.write_bytes(language.encode())
                    mtime = 1600000000 + 3600 * index
                    os.utime(page, (mtime, mtime))
                (root / "main" / "empty").mkdir()
                (root / "_versions.yml").write_bytes(b"main")
                create_doc_archive(root, output)
                builds.append(output.read_bytes())
                with zipfile.ZipFile(output) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(archive.read("example/_versions.yml"), b"main")
                    self.assertIn("example/main/empty/", archive.namelist())
                    for language in languages:
                        self.assertEqual(archive.read(f"example/main/{language}/café.html"), language.encode())
            self.assertEqual(*builds)

    def test_repeat_push_excludes_its_own_zip_and_drops_removed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "example"
            (root / "main").mkdir(parents=True)
            page = root / "main" / "index.html"
            page.write_bytes(b"before")
            other = root / "main" / "sample.zip"
            other.write_bytes(b"sample")
            output = root / "main.zip"
            create_doc_archive(root, output)
            initial = output.read_bytes()
            create_doc_archive(root, output)
            self.assertEqual(output.read_bytes(), initial)
            page.write_bytes(b"after")
            other.unlink()
            create_doc_archive(root, output)
            self.assertNotEqual(output.read_bytes(), initial)
            with zipfile.ZipFile(output) as archive:
                self.assertNotIn("example/main.zip", archive.namelist())
                self.assertNotIn("example/main/sample.zip", archive.namelist())
                self.assertEqual(archive.read("example/main/index.html"), b"after")
