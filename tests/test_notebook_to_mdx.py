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

import os
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

import nbformat

from doc_builder.commands.notebook_to_mdx import notebook_to_mdx, notebook_to_mdx_command, text_output_to_pre
from doc_builder.convert_md_to_mdx import NOTEBOOK_SOURCE_MARKER, convert_md_to_mdx


class NotebookToMdxTester(unittest.TestCase):
    def test_edit_link_uses_notebook_source_only_for_generated_markdown(self):
        with TemporaryDirectory() as tmp:
            docs = Path(tmp) / "cookbook" / "notebooks" / "en"
            nested = docs / "examples"
            nested.mkdir(parents=True)
            notebook = nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell("# Example\n\nExample text.")])
            nbformat.write(notebook, nested / "example.ipynb")
            prefix = "https://colab.research.google.com/github/huggingface/cookbook/blob/main/notebooks/en"
            notebook_to_mdx_command(
                Namespace(notebook_src=str(docs), output_dir=None, max_len=119, open_notebook_prefix=prefix)
            )

            page_info = {
                "package_name": "cookbook",
                "repo_owner": "huggingface",
                "repo_name": "cookbook",
                "version": "main",
                "language": "en",
                "path": nested / "example.md",
            }
            before = page_info.copy()
            converted = page_info["path"].read_text(encoding="utf-8")
            self.assertTrue(converted.startswith(NOTEBOOK_SOURCE_MARKER))
            result = convert_md_to_mdx(converted, page_info)
            self.assertIn(
                '<EditOnGithub source="https://github.com/huggingface/cookbook/blob/main/notebooks/en/examples/example.ipynb" />',
                result,
            )
            self.assertIn(f"{prefix}/examples/example.ipynb", result)
            self.assertNotIn(NOTEBOOK_SOURCE_MARKER.strip(), result)
            self.assertEqual(page_info, before)
            self.assertEqual(result, convert_md_to_mdx(converted, {**page_info, "path": str(page_info["path"])}))

            # A same-stem notebook may exist next to handwritten Markdown; presence alone isn't provenance.
            page_info["path"].write_text("# Authored Markdown", encoding="utf-8")
            result = convert_md_to_mdx(page_info["path"].read_text(encoding="utf-8"), page_info)
            self.assertIn(
                '<EditOnGithub source="https://github.com/huggingface/cookbook/blob/main/notebooks/en/examples/example.md" />',
                result,
            )
            self.assertNotIn("example.ipynb", result)

    def test_notebook_provenance_does_not_depend_on_colab_or_guess_other_output_directories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            notebook_path = root / "example.ipynb"
            nbformat.write(nbformat.v4.new_notebook(), notebook_path)
            args = Namespace(notebook_src=str(notebook_path), output_dir=None, max_len=119, open_notebook_prefix=None)
            notebook_to_mdx_command(args)
            self.assertTrue((root / "example.md").read_text(encoding="utf-8").startswith(NOTEBOOK_SOURCE_MARKER))

            args.notebook_src = os.path.relpath(notebook_path)
            args.output_dir = os.path.relpath(root)
            notebook_to_mdx_command(args)
            self.assertTrue((root / "example.md").read_text(encoding="utf-8").startswith(NOTEBOOK_SOURCE_MARKER))

            other = root / "output"
            other.mkdir()
            args.output_dir = str(other)
            notebook_to_mdx_command(args)
            self.assertFalse((other / "example.md").read_text(encoding="utf-8").startswith(NOTEBOOK_SOURCE_MARKER))

    def test_text_output_to_pre_escapes_tag_like_text(self):
        # Tag-like text in an output (CLI help placeholders, object reprs) must be escaped,
        # otherwise it reaches the Svelte compiler as raw markup and fails the doc build.
        result = text_output_to_pre("--model-id <MODEL_ID>\nSee <https://hf.co/models>")
        self.assertEqual(result, "<pre>\n--model-id &lt;MODEL_ID&gt;\nSee &lt;https://hf.co/models&gt;\n</pre>")

        result = text_output_to_pre("<transformers.trainer.Trainer object at 0x7f0000000000>")
        self.assertNotIn("<transformers", result)
        self.assertIn("&lt;transformers.trainer.Trainer object at 0x7f0000000000&gt;", result)

    def test_text_output_to_pre_strips_ansi_sequences(self):
        # Color codes and cursor-control sequences (as emitted by CLI tools and progress bars).
        result = text_output_to_pre("\x1b[1m\x1b[4mOptions:\x1b[0m\n\x1b[?25l⠋ loading\x1b[?25h done")
        self.assertEqual(result, "<pre>\nOptions:\n⠋ loading done\n</pre>")

    def test_notebook_to_mdx_escapes_stream_output(self):
        notebook = {
            "cells": [
                {
                    "cell_type": "code",
                    "source": "!text-generation-launcher -h",
                    "outputs": [
                        {
                            "output_type": "stream",
                            "name": "stdout",
                            "text": "\x1b[1mUsage:\x1b[0m --model-id <MODEL_ID>",
                        }
                    ],
                }
            ]
        }
        mdx = notebook_to_mdx(notebook, max_len=119)
        self.assertIn("<pre>\nUsage: --model-id &lt;MODEL_ID&gt;\n</pre>", mdx)
        self.assertNotIn("<MODEL_ID>", mdx)
        self.assertNotIn("\x1b", mdx)
