# Copyright 2026 The HuggingFace Team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from watchdog.events import FileModifiedEvent, FileMovedEvent

from doc_builder.commands.preview import WatchEventHandler


class PreviewWatchTester(unittest.TestCase):
    def test_atomic_save_rebuilds_both_nested_preview_routes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            source = docs / "nested" / "guide.md"
            source.parent.mkdir(parents=True)
            source.write_text("# Before\n\nOriginal preview text.\n", encoding="utf-8")
            routes = root / "routes"
            handler = WatchEventHandler(
                Namespace(
                    path_to_docs=str(docs), library_name="dummy", version="main", language="en", not_python_module=True
                ),
                {},
                routes,
            )
            handler.on_modified(FileModifiedEvent(str(source)))
            svelte_route = routes / "nested" / "guide" / "+page.svelte"
            markdown_route = routes / "nested" / "guide.md"
            for route in (svelte_route, markdown_route):
                self.assertIn("Original preview text.", route.read_text(encoding="utf-8"))

            # Editors often replace a file with a sibling temporary file instead of modifying it in place.
            temporary = source.with_suffix(".tmp")
            temporary.write_text("# After\n\nUpdated preview text.\n", encoding="utf-8")
            temporary.replace(source)
            handler.on_moved(FileMovedEvent(str(temporary), str(source)))
            for route in (svelte_route, markdown_route):
                text = route.read_text(encoding="utf-8")
                self.assertIn("Updated preview text.", text)
                self.assertNotIn("Original preview text.", text)

    def test_markdown_events_outside_documentation_root_are_ignored(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            outside = root / "docs-other" / "README.md"
            handler = WatchEventHandler(Namespace(path_to_docs=str(docs)), {}, root / "routes")
            with patch.object(handler, "build") as build:
                handler.on_modified(FileModifiedEvent(str(outside)))
                handler.on_moved(FileMovedEvent(str(outside.with_suffix(".tmp")), str(outside)))
                build.assert_not_called()
