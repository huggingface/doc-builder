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

import re
import tempfile
import time
import unittest
from pathlib import Path

import yaml

from doc_builder.translate_docs import llms_pages
from doc_builder.utils import (
    build_markdown_pointer,
    docs_base_url,
    localize_markdown_pointer,
    markdown_meta_description,
    markdown_page_description,
    markdown_page_tasks,
    markdown_page_title,
    markdown_pointer,
    split_markdown_pointer,
    write_llms_feeds,
    write_markdown_pages,
    write_markdown_route_file,
)

BASE = "https://huggingface.co/docs/lerobot/main"

TOCTREE = [
    {
        "title": "Get started",
        "sections": [
            {"local": "index", "title": "LeRobot"},
            {"local": "installation", "title": "Installation"},
        ],
    },
    {
        "title": "Policies",
        "sections": [
            {"local": "act", "title": "ACT"},
            {
                "local": "vla/index",
                "title": "VLAs [beta]",
                "sections": [{"local": "vla/pi0", "title": "π₀ (Pi0)"}],
            },
            {"local": "evo1", "title": "EVO1"},
        ],
    },
    {"local": "act", "title": "ACT again"},
    {
        "title": "API",
        "sections": [{"title": "Main classes", "sections": [{"local": "api/robots", "title": "Robots"}]}],
    },
]

PAGES = {
    "index.md": "# LeRobot\n\n![logo](logo.png)\n\n**Machine learning for real-world robotics**\n\nMore.",
    "installation.md": "# Installation\n\n> [!TIP]\n> Use conda.\n\nThis guide uses conda (e.g. miniforge). Then...",
    "act.md": "# ACT (Action Chunking with Transformers)\n\nACT is a lightweight policy. It is fast.",
    "vla/index.md": "# VLAs\n\n[Paper](https://arxiv.org) · [Code](https://github.com)\n\nVision-language-action models.",
    "vla/pi0.md": "# π₀\n\n```python\n# not a title\n```\n\nπ₀ is a VLA from Physical Intelligence.",
    "evo1.md": "# EVO1\n\nEVO1 is a VLA policy.",
    "api/robots.md": "# Robots\n\nEvery robot implements the `Robot` interface: connect, read, act.",
    "policy_evo1_README.md": "# EVO1\n\nThe EVO1 integration.",
    "policy_act_README.md": "## Paper\n\nhttps://tonyzhaozh.github.io/aloha\n\n## Citation\n\n```bibtex\n@article{x}\n```",
}


class LlmsFeedsTester(unittest.TestCase):
    def write(self, toctree=TOCTREE, pages=PAGES):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name) / "lerobot" / "main" / "en"
        output_dir.mkdir(parents=True)
        if toctree is not None:
            (output_dir / "_toctree.yml").write_text(yaml.safe_dump(toctree, allow_unicode=True), encoding="utf-8")
        written = write_llms_feeds(output_dir, list(pages.items()), package_name="lerobot", version="main")
        return output_dir, written

    def test_llms_txt_follows_the_table_of_contents(self):
        output_dir, written = self.write()
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        sections = {
            "get-started": "Get started",
            "policies": "Policies",
            "api": "API",
            "optional": "Optional",
        }
        self.assertEqual(written, ["llms.txt", "llms-full.txt"] + [f"llms-full/{slug}.txt" for slug in sections])
        header, index = llms.split("\n## Get started\n")
        self.assertTrue(header.startswith("# LeRobot\n\n> Machine learning for real-world robotics\n"))
        for slug, title in sections.items():
            self.assertRegex(header, rf"- \[{title}\]\({BASE}/llms-full/{slug}\.txt\): \d pages?, \d+ KB")
        self.assertEqual(
            index.strip().split("\n"),
            [
                f"- [LeRobot]({BASE}/index.md): Machine learning for real-world robotics",
                # callouts and abbreviations are not where a description stops
                f"- [Installation]({BASE}/installation.md): This guide uses conda (e.g. miniforge).",
                "",
                "## Policies",
                "",
                # sidebar titles; a page listed twice is listed once
                f"- [ACT]({BASE}/act.md): ACT is a lightweight policy.",
                f"- [EVO1]({BASE}/evo1.md): EVO1 is a VLA policy.",
                "",
                "### VLAs [beta]",
                "",
                # a group's own page comes first; a line of links isn't a description
                f"- [VLAs \\[beta\\]]({BASE}/vla/index.md): Vision-language-action models.",
                f"- [π₀ (Pi0)]({BASE}/vla/pi0.md): π₀ is a VLA from Physical Intelligence.",
                "",
                "## API",
                "",
                "### Main classes",
                "",
                f"- [Robots]({BASE}/api/robots.md): Every robot implements the `Robot` interface: connect, read, act.",
                "",
                "## Optional",
                "",
                # pages outside the sidebar: their H1 (never a `##`), told apart from a listed page of the same name
                f"- [Policy act README]({BASE}/policy_act_README.md)",
                f"- [EVO1 (policy_evo1_README)]({BASE}/policy_evo1_README.md): The EVO1 integration.",
            ],
        )

    def test_full_text(self):
        output_dir, _ = self.write()
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        full = (output_dir / "llms-full.txt").read_text(encoding="utf-8")
        self.assertTrue(full.startswith(llms.rstrip("\n")))
        self.assertIn(f"### ACT\n{BASE}/act.md\n\n# ACT (Action Chunking with Transformers)\n", full)
        self.assertLess(full.index("vla/pi0.md\n\n"), full.index("api/robots.md\n\n"))

        policies = (output_dir / "llms-full" / "policies.txt").read_text(encoding="utf-8")
        self.assertTrue(policies.startswith(f"# LeRobot: Policies\n\n## Policies\n\n- [ACT]({BASE}/act.md)"))
        self.assertIn("EVO1 is a VLA policy.", policies)
        self.assertNotIn("Every robot implements", policies)

    def test_without_table_of_contents(self):
        output_dir, written = self.write(toctree=None, pages={"b.md": "# B\n\nBee.", "a.md": "# A\n\nAy."})
        self.assertEqual(written, ["llms.txt", "llms-full.txt", "llms-full/docs.txt"])
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        self.assertIn(f"## Docs\n\n- [B]({BASE}/b.md): Bee.\n- [A]({BASE}/a.md): Ay.\n", llms)

    def test_translated_llms_txt_is_parsed(self):
        # the translation job reads the English llms.txt back: the pages it lists, in order
        output_dir, _ = self.write()
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        order, base = llms_pages(llms, list(PAGES))
        self.assertEqual(base, BASE)
        self.assertEqual(order[:4], ["index.md", "installation.md", "act.md", "evo1.md"])
        self.assertEqual(set(order), set(PAGES))


BIG_BASE = "https://huggingface.co/docs/big/main"
BIG_TOCTREE = [
    {
        "title": "Guides",
        "sections": [{"local": "index", "title": "Big"}]
        + [{"local": f"guide{i}", "title": f"Guide {i}"} for i in range(12)],
    },
    {
        "title": "API",
        "sections": [
            {"title": "Models", "sections": [{"local": f"model_doc/m{i}", "title": f"M{i}"} for i in range(12)]}
        ],
    },
]
BIG_PAGES = {"index.md": "# Big\n\nBig docs."}
for _i in range(12):
    BIG_PAGES[f"guide{_i}.md"] = (
        f"# Guide {_i}\n\nThis guide explains how to do thing number {_i} in a lot of detail, with every option and "
        "caveat spelled out. More.\n\n" + "Body text. " * 30
    )
    BIG_PAGES[f"model_doc/m{_i}.md"] = (
        f"# M{_i}\n\nM{_i} was proposed in a paper by a long list of authors whose names all appear here.\n\n"
        f"## M{_i}Config[[big.M{_i}Config]]\n\nConfig.\n\n"
        f"## M{_i}ForObjectDetection[[big.M{_i}ForObjectDetection]]\n\nDetects.\n\n"
        f"## M{_i}ForCausalLM\n\n" + "Generates. " * 20
    )
# table-of-contents order
BIG_ORDER = ["index.md"] + [f"guide{i}.md" for i in range(12)] + [f"model_doc/m{i}.md" for i in range(12)]


class BigDocsTester(unittest.TestCase):
    """Docs whose feeds don't fit in one fetch (`fetch_cap`, small here) get feeds that do."""

    def write(self, fetch_cap, toctree=BIG_TOCTREE, pages=BIG_PAGES):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name) / "big" / "main" / "en"
        output_dir.mkdir(parents=True)
        (output_dir / "_toctree.yml").write_text(yaml.safe_dump(toctree), encoding="utf-8")
        written = write_llms_feeds(
            output_dir, list(pages.items()), package_name="big", version="main", fetch_cap=fetch_cap
        )
        return output_dir, written

    def test_small_enough_docs_keep_their_feeds(self):
        output_dir, written = self.write(fetch_cap=100_000)
        self.assertEqual(written, ["llms.txt", "llms-full.txt", "llms-full/guides.txt", "llms-full/api.txt"])
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        self.assertIn(f"- [M0]({BIG_BASE}/model_doc/m0.md): M0 was proposed in a paper", llms)
        full = (output_dir / "llms-full.txt").read_text(encoding="utf-8")
        self.assertTrue(full.startswith(llms.rstrip("\n")))

    def test_sections_are_split_into_files_that_fit(self):
        output_dir, written = self.write(fetch_cap=3000)
        files = [path for path in written if re.fullmatch(r"llms-full/\S+-\d+\.txt", path)]
        self.assertEqual(files[0], "llms-full/guides-1.txt")
        self.assertIn("llms-full/all.txt", written)
        pages = []
        for path in files:
            text = (output_dir / path).read_text(encoding="utf-8")
            self.assertLessEqual(len(text), 3000, path)
            pages += re.findall(rf"^{re.escape(BIG_BASE)}/(\S+)\.md$", text, re.M)
        # every page, once, in table-of-contents order
        self.assertEqual(pages, [p.removesuffix(".md") for p in BIG_ORDER])
        part = (output_dir / files[-1]).read_text(encoding="utf-8")
        self.assertRegex(part, r"^# Big: API \(part \d of \d\)\n\n## API\n\n### Models\n\n- \[M")

    def test_section_files_have_their_own_names(self):
        # "Guides" is split into guides-1, guides-2, ...: the section "Guides 2" gets another name
        toctree = BIG_TOCTREE + [{"title": "Guides 2", "sections": [{"local": "extra", "title": "Extra"}]}]
        pages = {**BIG_PAGES, "extra.md": "# Extra\n\nOne more page."}
        output_dir, written = self.write(fetch_cap=3000, toctree=toctree, pages=pages)
        self.assertEqual(len(written), len(set(written)))
        self.assertIn("llms-full/guides-2.txt", written)
        extra = [path for path in written if "Extra" in (output_dir / path).read_text(encoding="utf-8")]
        self.assertIn("llms-full/guides-2-2.txt", extra)
        guides_2 = (output_dir / "llms-full/guides-2.txt").read_text(encoding="utf-8")
        self.assertTrue(guides_2.startswith("# Big: Guides (part 2 of"))

    def test_llms_full_lists_the_files_and_their_pages(self):
        output_dir, written = self.write(fetch_cap=3000)
        full = (output_dir / "llms-full.txt").read_text(encoding="utf-8")
        self.assertLessEqual(len(full), 3000)
        self.assertIn(f"[llms-full/all.txt]({BIG_BASE}/llms-full/all.txt)", full)
        self.assertRegex(
            full, rf"- \[Guides, part 1 of \d\]\({BIG_BASE}/llms-full/guides-1\.txt\): \d pages, \d+ KB: Big, Guide 0"
        )
        for path in written:
            if re.fullmatch(r"llms-full/\S+-\d+\.txt", path):
                self.assertIn(f"({BIG_BASE}/{path})", full)
        everything = (output_dir / "llms-full" / "all.txt").read_text(encoding="utf-8")
        self.assertIn("Generates. Generates.", everything)

    def test_split_section_keeps_its_name(self):
        # Before it was split, the section was llms-full/guides.txt, and the docs bucket keeps old files:
        # that URL now lists the parts, instead of serving the text of an old build.
        output_dir, written = self.write(fetch_cap=3000)
        parts = [path for path in written if re.fullmatch(r"llms-full/guides-\d+\.txt", path)]
        self.assertGreater(len(parts), 1)
        self.assertIn("llms-full/guides.txt", written)
        listing = (output_dir / "llms-full" / "guides.txt").read_text(encoding="utf-8")
        self.assertTrue(listing.startswith("# Big: Guides\n"))
        self.assertLessEqual(len(listing), 3000)
        self.assertEqual(re.findall(rf"\({re.escape(BIG_BASE)}/(llms-full/guides-\d+\.txt)\)", listing), parts)
        self.assertIn(": Big, Guide 0", listing)
        # a section that fits in one file has no list
        output_dir, written = self.write(fetch_cap=100_000)
        self.assertEqual(
            (output_dir / "llms-full" / "guides.txt").read_text(encoding="utf-8").splitlines()[0], "# Big: Guides"
        )
        self.assertIn("Body text.", (output_dir / "llms-full" / "guides.txt").read_text(encoding="utf-8"))

    def test_page_longer_than_a_fetch_gets_its_own_file(self):
        output_dir, written = self.write(fetch_cap=600)
        full = (output_dir / "llms-full.txt").read_text(encoding="utf-8")
        self.assertRegex(full, r"- \[API, part \d+ of \d+\]\(\S+\): 1 page, \d+ KB \(longer than one fetch\): M0\n")

    def test_llms_txt_fits_in_one_fetch(self):
        output_dir, _ = self.write(fetch_cap=3000)
        llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
        self.assertLessEqual(len(llms), 3000)
        self.assertIn(f"\nLinks are relative to {BIG_BASE}/.\n", llms)
        self.assertIn(f"[llms-full.txt]({BIG_BASE}/llms-full.txt) lists them", llms)
        # every page is still listed; a model page keeps its tasks
        self.assertEqual(len(re.findall(r"^- \[", llms, re.M)), len(BIG_PAGES))
        self.assertRegex(llms, r"\n- \[M0\]\(model_doc/m0\.md\): object detection, causal LM")
        # the translation job reads relative links back
        order, base = llms_pages(llms, list(BIG_PAGES))
        self.assertEqual(order, BIG_ORDER)
        self.assertEqual(base, BIG_BASE)

    def test_descriptions_get_shorter_until_llms_txt_fits(self):
        lengths = []
        for fetch_cap in (3000, 2000, 1300):
            output_dir, _ = self.write(fetch_cap=fetch_cap)
            llms = (output_dir / "llms.txt").read_text(encoding="utf-8")
            self.assertLessEqual(len(llms), fetch_cap)
            lengths.append(len(re.search(r"^- \[Guide 0\].*$", llms, re.M).group(0)))
        self.assertEqual(lengths, sorted(lengths, reverse=True))
        self.assertEqual(lengths[-1], len("- [Guide 0](guide0.md)"))


class PageTitleAndDescriptionTester(unittest.TestCase):
    def test_title(self):
        self.assertEqual(markdown_page_title("# Robots[[robots]]\n\nText"), "Robots")
        self.assertEqual(markdown_page_title("```py\n# comment\n```\n\n# **Real** title"), "Real title")
        self.assertIsNone(markdown_page_title("## Paper\n\nhttps://example.com"))

    def test_description(self):
        self.assertEqual(markdown_page_description("# T\n\n- a list\n\n| a | b |\n\nFinally. More."), "Finally.")
        self.assertEqual(markdown_page_description("# T\n\n**Option: conda**\n\nUse [conda](x)."), "Use conda.")
        self.assertEqual(markdown_page_description("# 标题\n\n这是第一句。这是第二句。"), "这是第一句。")
        self.assertEqual(markdown_page_description("# T\n\nhttps://example.com\n"), "")
        long = markdown_page_description("# T\n\n" + "word " * 100)
        self.assertTrue(long.endswith("…") and len(long) <= 201)

    def test_meta_description(self):
        # from the page source: doc-builder links and code spans become plain text
        source = "# ViT\n\n[`ViTModel`] wraps a [ViT](https://arxiv.org) `encoder`. More."
        self.assertEqual(markdown_meta_description(source), "ViTModel wraps a ViT encoder.")
        # the text doc-builder shows for a link, [Name] that isn't one, and inline HTML
        source = (
            "# Trainer\n\n[[open-in-colab]]\n\nRun [`~transformers.Trainer`] or [Trainer] with "
            "[`Trainer.train#resume`] and <kbd>Ctrl</kbd> -> <b>done</b>. More."
        )
        self.assertEqual(markdown_meta_description(source), "Run Trainer or Trainer with resume and Ctrl -> done.")
        # A page without an H1 (transformers' gpt_neo.md starts at "## GPT-Neo") doesn't take its license
        # comment, nor the text before its first heading: the same description as in llms.txt.
        source = (
            "<!--Copyright 2021 The HuggingFace Team.\n\nLicensed under the Apache License, Version 2.0. More.\n\n-->\n"
            "*This model was released on 2021-03-21.*\n\n## GPT-Neo\n\n<!-- a note\n\nwith a gap -->\n\n"
            "GPT-Neo is an open-source alternative to GPT-3. More."
        )
        self.assertEqual(markdown_meta_description(source), "GPT-Neo is an open-source alternative to GPT-3.")

    def test_tasks(self):
        page = (
            "# RF-DETR\n\n## RfDetrConfig[[transformers.RfDetrConfig]]\n\n"
            "## RfDetrForObjectDetection[[transformers.RfDetrForObjectDetection]]\n\n"
            "## LlamaForCausalLM\n\n## BartForSeq2SeqLM\n\n## BertForPreTraining\n\n"
            "## Wav2Vec2ForCTC\n\n## OtherForObjectDetection\n\n```py\n## NotForAHeading\n```\n\n### SubForTask\n"
        )
        self.assertEqual(
            markdown_page_tasks(page), ["object detection", "causal LM", "seq2seq LM", "pretraining", "CTC"]
        )
        self.assertEqual(markdown_page_tasks("# Auto\n\n## AutoConfig\n\n## Forecasting"), [])


class MarkdownPointerTester(unittest.TestCase):
    def test_base_url(self):
        self.assertEqual(docs_base_url("transformers", "main", "en"), "https://huggingface.co/docs/transformers/main")
        self.assertEqual(
            docs_base_url("transformers", "v4.0.0", "ja"), "https://huggingface.co/docs/transformers/v4.0.0/ja"
        )
        # Docs that aren't a Python library have no version in the URL. Courses live under /learn.
        self.assertEqual(docs_base_url("hub", "main", "en", is_python_module=False), "https://huggingface.co/docs/hub")
        self.assertEqual(
            docs_base_url("llm-course", "main", "fr", False), "https://huggingface.co/learn/llm-course/fr"
        )

    def test_pointer_links_to_llms_txt(self):
        self.assertIn(f"{BASE}/llms.txt", markdown_pointer(BASE))

    def test_split(self):
        page = "# Title\n\nBody.\n"
        self.assertEqual(split_markdown_pointer(markdown_pointer(BASE) + page), (markdown_pointer(BASE), page))
        # A page with no header, or one that starts with its own quote, is returned unchanged.
        self.assertEqual(split_markdown_pointer(page), ("", page))
        quote = "> A quote.\n\n" + page
        self.assertEqual(split_markdown_pointer(quote), ("", quote))
        # Even when the quote links to an llms.txt: only doc-builder's own header is removed.
        quote = "> Fetch https://example.com/llms.txt for the index.\n\n" + page
        self.assertEqual(split_markdown_pointer(quote), ("", quote))
        self.assertEqual(localize_markdown_pointer(split_markdown_pointer(quote)[0], "ja"), "")

    def test_split_long_first_line(self):
        # A long quote on the first line (an inline image) is not searched for the header over and over.
        page = "> ![](data:image/png;base64," + "A" * 200_000 + ")\n\nBody"
        start = time.perf_counter()
        self.assertEqual(split_markdown_pointer(page), ("", page))
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_copy_menu_removes_the_header(self):
        # The "Copy page" menu removes the header with its own copy of `_MARKDOWN_POINTER_RE`.
        svelte = Path(__file__).parents[1] / "kit" / "src" / "lib" / "CopyLLMTxtMenu.svelte"
        source = re.search(r"const MARKDOWN_POINTER_RE = /(.+)/;", svelte.read_text(encoding="utf-8")).group(1)
        js_regex = re.compile(source.replace("\\/", "/"))  # `^` without the `m` flag: the start of the text
        page = "# Title\n\nBody.\n"
        self.assertEqual(js_regex.sub("", markdown_pointer(BASE) + page, count=1), page)
        self.assertEqual(js_regex.sub("", markdown_pointer(f"{BASE}/ja") + page, count=1), page)
        release = build_markdown_pointer("transformers", "v5.0.0", "ja")
        self.assertEqual(js_regex.sub("", release + page, count=1), page)
        quote = "> Fetch https://example.com/llms.txt for the index.\n\n" + page
        self.assertEqual(js_regex.sub("", quote, count=1), quote)

    def test_pages_start_with_the_pointer_but_feeds_dont(self):
        items = [("index.md", "# LeRobot\n\nRobots for everyone."), ("guides/act.md", "# ACT\n\nAction chunking.")]
        with tempfile.TemporaryDirectory() as directory:
            write_markdown_pages(directory, items, markdown_pointer(BASE))
            write_llms_feeds(Path(directory), items, base_url=BASE)
            page = (Path(directory) / "guides" / "act.md").read_text(encoding="utf-8")
            self.assertEqual(split_markdown_pointer(page), (markdown_pointer(BASE), "# ACT\n\nAction chunking."))
            full = (Path(directory) / "llms-full.txt").read_text(encoding="utf-8")
        self.assertNotIn("Agents:", full)
        self.assertIn("Action chunking.", full)

    def test_route_file_starts_with_the_pointer(self):
        # `doc-builder preview` writes each Markdown route file once, header included
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "act.mdx"
            source.write_text("<script>let x;</script>\n# ACT\n\nAction chunking.", encoding="utf-8")
            destination = Path(directory) / "routes" / "act.md"
            content = write_markdown_route_file(source, destination, markdown_pointer(BASE))
            self.assertEqual(content.strip(), "# ACT\n\nAction chunking.")
            self.assertEqual(destination.read_text(encoding="utf-8"), markdown_pointer(BASE) + content)

    def test_localize(self):
        self.assertEqual(localize_markdown_pointer(markdown_pointer(BASE), "ja"), markdown_pointer(f"{BASE}/ja"))
        self.assertEqual(localize_markdown_pointer("", "ja"), "")

    def test_release_pointer_names_its_version_and_the_latest_docs(self):
        pointer = build_markdown_pointer("transformers", "v5.0.0", "en")
        self.assertTrue(pointer.startswith("> Agents: this page is for transformers v5.0.0,"))
        # Later releases rename and remove pages, so the header links to the latest index and promises no page path.
        self.assertIn("For the latest docs, start at https://huggingface.co/docs/transformers/llms.txt (", pointer)
        self.assertIn("Fetch https://huggingface.co/docs/transformers/v5.0.0/llms.txt", pointer)
        page = "# FSDP\n"
        self.assertEqual(split_markdown_pointer(pointer + page), (pointer, page))
        # A translated page keeps the version note, and both of its links point to the translation.
        self.assertEqual(
            localize_markdown_pointer(pointer, "ja"), build_markdown_pointer("transformers", "v5.0.0", "ja")
        )
        localized = localize_markdown_pointer(pointer, "ja")
        self.assertIn("start at https://huggingface.co/docs/transformers/ja/llms.txt (", localized)
        self.assertIn("Fetch https://huggingface.co/docs/transformers/v5.0.0/ja/llms.txt", localized)

    def test_main_and_non_module_pointers_have_no_version_note(self):
        self.assertEqual(build_markdown_pointer("lerobot", "main"), markdown_pointer(BASE))
        # A repo whose default branch isn't `main` builds its dev docs under that branch's name
        self.assertEqual(
            build_markdown_pointer("lerobot", "develop", default_version="develop"),
            markdown_pointer("https://huggingface.co/docs/lerobot/develop"),
        )
        self.assertEqual(
            build_markdown_pointer("hub", "v1.0.0", is_python_module=False),
            markdown_pointer("https://huggingface.co/docs/hub"),
        )


if __name__ == "__main__":
    unittest.main()
