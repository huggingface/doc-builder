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

import html
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from doc_builder import translate_html as th

DATA = Path(__file__).parent / "data" / "translate"


def read(name):
    return (DATA / name).read_text(encoding="utf-8")


class TranslateHtmlTester(unittest.TestCase):
    def test_hydration_safety(self):
        self.assertTrue(th.is_hydration_safe(th.split_page(read("page.html"))[1]))
        # built before huggingface/doc-builder#851: stray module scripts and text-node headings
        self.assertFalse(th.is_hydration_safe(th.split_page(read("page_before_851.html"))[1]))

    def test_blocks(self):
        _, body = th.split_page(read("page.html"))
        blocks = th.find_blocks(body)
        texts = [th.visible_text(body[b.start : b.end]) for b in blocks]
        self.assertIn("Hydration check", texts)
        self.assertIn("Text of the second option.", texts)  # inactive options are in the HTML
        # code blocks and UI strings outside blocks are never prose
        self.assertFalse(any("import" in t for t in texts))
        heading = next(b for b in blocks if b.tag == "h1")
        self.assertEqual(heading.anchor, "hydration-check")
        self.assertFalse(th.is_static(body, heading))  # headings carry hydration markers
        # the docstring signature is code
        self.assertFalse(any(t.startswith("( text") for t in texts))

    def test_raw_html_prose_outside_blocks(self):
        # raw HTML in the docs (e.g. the Hub index's cards): no <p> or <li>, prose straight in divs and links
        body = (
            '<div class="grid"><div class="card"><div class="title"><svg><path d="M0"></path></svg> Subscriptions'
            ' &amp; Plans</div> <a href="./pro">PRO subscription</a> <a href="./sso">Single Sign-On</a></div></div>'
        )
        blocks = th.find_blocks(body)
        self.assertEqual(
            [[n.raw.strip() for n in b.nodes] for b in blocks],
            [["PRO subscription", "Single Sign-On"], ["Subscriptions &amp; Plans"]],
        )
        card, title = blocks
        self.assertTrue(card.has_children)  # the title is translated on its own
        self.assertTrue(th.is_static(body, title))
        # component output, which hydration walks into, is not raw HTML
        self.assertEqual(th.find_blocks('<div class="menu"><button><!---->Copy page<!----></button></div>'), [])

    def test_docstring_parameter_segments(self):
        _, body = th.split_page(read("page.html"))
        block = next(b for b in th.find_blocks(body) if "Whether to pad" in body[b.start : b.end])
        segments = th.segments(body, block)
        # the parameter name and the punctuation after its type are not prose
        self.assertEqual(segments[0], {"fixed": "padding (bool,"})
        self.assertIn({"fixed": "False ) —"}, segments)
        self.assertEqual(segments[-1], {"id": 2, "text": "Whether to pad the output."})
        edits = th.replace_text_nodes(
            block, {"0": "省略可能", "1": "デフォルトは", "2": "出力をパディングするかどうか。"}
        )
        translated = th.visible_text(th.apply_edits(body[: block.end], edits)[block.start :])
        self.assertEqual(translated, "padding (bool, 省略可能, デフォルトは False) — 出力をパディングするかどうか。")

    def test_markup_round_trip(self):
        _, body = th.split_page(read("page.html"))
        static = [b for b in th.find_blocks(body) if th.is_static(body, b)]
        self.assertTrue(static)
        for block in static:
            inner = body[block.start : block.end]
            markup, elements = th.to_markup(inner)
            th.markup_structure(markup)
            self.assertEqual(th.from_markup(markup, elements), inner)

    def test_markup_example(self):
        markup, elements = th.to_markup('See <a href="/x">the guide</a> and <code>a &lt; b</code>.')
        self.assertEqual(markup, "See <t0>the guide</t0> and <c1>a &lt; b</c1>.")
        translated = "<c1>a &lt; b</c1> と <t0>ガイド</t0> を参照してください。"
        th.check_markup(markup, translated)  # tags may move
        self.assertEqual(
            th.from_markup(translated, elements),
            '<code>a &lt; b</code> と <a href="/x">ガイド</a> を参照してください。',
        )

    def test_repeated_prefix_punctuation_is_not_doubled(self):
        body = "<li><!---->If an <code>int</code>, compute logits.</li>"
        block = th.find_blocks(body)[0]
        edits = th.replace_text_nodes(block, {"0": "Если передано значение типа", "1": ", вычислить logits."})
        self.assertEqual(
            th.visible_text(th.apply_edits(body, edits)), "Если передано значение типа int, вычислить logits."
        )

    def test_invented_tags_are_dropped(self):
        # models wrap names in code tags of their own; the tag goes, the name stays as text
        answer = th.drop_invented_tags("This uses ByteFallback.", "Isso usa <cN>ByteFallback</cN> <c7>x</c7>.")
        self.assertEqual(answer, "Isso usa ByteFallback x.")
        self.assertEqual(th.drop_invented_tags("See <t0>it</t0>", "Veja <t0>isso</t0>"), "Veja <t0>isso</t0>")
        wrapped = '<comment id="c1">حمّل مُجمِّع بيانات.</comment>'
        self.assertEqual(th.drop_invented_tags("Load a data collator.", wrapped), "حمّل مُجمِّع بيانات.")

    def test_code_also_in_prose_is_not_a_repeat(self):
        # "-100" is both code and prose in the source, so the translation may keep both
        th.check_markup("Use <c0>-100</c0> or -100 here", "<c0>-100</c0> または -100 を使います")

    def test_code_may_be_mentioned_twice(self):
        markup, elements = th.to_markup("Call the <code>Module</code> instance instead.")
        answer = "<c0>Module</c0> 인스턴스는 … 이 함수 대신 <c0>Module</c0> 인스턴스를 호출해야 합니다."
        th.check_markup(markup, answer)
        self.assertEqual(th.from_markup(answer, elements).count("<code>Module</code>"), 2)

    def test_tag_shape_must_not_change(self):
        markup, _ = th.to_markup('See <a href="/x">the guide</a> and <code>pip</code>.')
        for bad in [
            "<t0/> と <c1>pip</c1> を参照",  # a link as a self-closing tag would leave <a> unclosed
            "<t0>ガイド</c0> と <c1>pip</c1>",  # closed by a tag of another kind
            "<t0>ガイド</t0/> と <c1>pip</c1>",  # closed by a self-closing tag
        ]:
            with self.assertRaises(ValueError, msg=bad):
                th.check_markup(markup, bad)

    def test_empty_answer_is_rejected(self):
        from doc_builder.translate_model import TranslationFailed, Translator

        with self.assertRaises(TranslationFailed):
            Translator("ja", {}, complete=lambda messages, **kwargs: "").translate_markup("Load a model for training.")

    def test_check_markup_rejects(self):
        markup = "Use <t0><c1>Trainer</c1></t0> with <c2>bf16=True</c2>."
        for bad in [
            "Use <c1>Trainer</c1> with <c2>bf16=True</c2>.",  # dropped link
            "<t0><c1>Trainer</c1></t0> <t0>x</t0> <c2>bf16=True</c2>",  # duplicated tag
            "<t0><c1>Trainer</c1></t0> <c2>bf16=True</c2> <c2>fp16=True</c2>",  # duplicated code, changed
            "<t0><c1>Trainer</c1></t0> と <c2>fp16=True</c2>",  # changed code
            "<c1>Trainer</c1> <t0></t0> <c2>bf16=True</c2>",  # different nesting
            "<t0><c1>Trainer</c1></t0> で bf16=True <c2>bf16=True</c2>",  # code outside its tag
            "<t0><c1>Trainer</c1></t0> <b> <c2>bf16=True</c2>",  # raw markup
        ]:
            with self.assertRaises(ValueError, msg=bad):
                th.check_markup(markup, bad)

    def test_rewrite_links(self):
        body = '<a href="/docs/lib/main/en/guide#x">g</a><link href="/docs/lib/main/en/_app/a.js"><a href="/docs/other/main/en/p">o</a>'
        self.assertEqual(
            th.rewrite_links(body, "lib", "main", "ja"),
            '<a href="/docs/lib/main/ja/guide#x">g</a><link href="/docs/lib/main/en/_app/a.js"><a href="/docs/other/main/en/p">o</a>',
        )

    def test_translate_metadata(self):
        metadata, _ = th.split_page(read("page.html"))
        translated = th.translate_metadata(
            metadata, {"hydration-check": 'ハイドレーション "確認"', "options": "オプション"}
        )
        # decode the way moon-landing does
        data = json.loads(html.unescape(re.search(r'content="(\{.*\})"', translated)[1]).replace("\\\\", "\\"))
        self.assertEqual(data["title"], 'ハイドレーション "確認"')
        self.assertEqual([s["title"] for s in data["sections"]][:1], ["オプション"])
        self.assertEqual(th.page_title(translated), 'ハイドレーション "確認"')

    def test_translate_metadata_description(self):
        # line 1 as the kit writes it for a page with a description (see `withDescription` in convert_md_to_mdx.py)
        metadata, _ = th.split_page(read("page.html"))
        metadata = metadata.replace(
            "&quot;depth&quot;:1}",
            "&quot;depth&quot;:1,&quot;description&quot;:&quot;Map \\u005cd \\&quot;x\\&quot; -\\u003e y &amp; z.&quot;}",
        )
        self.assertEqual(th.page_description(metadata), 'Map \\d "x" -> y & z.')
        translated = th.translate_metadata(metadata, {"options": "オプション"}, '\\d "x" を y と z に -> 対応')
        data = json.loads(html.unescape(re.search(r'content="(\{.*\})"', translated)[1]).replace("\\\\", "\\"))
        self.assertEqual(data["description"], '\\d "x" を y と z に -> 対応')
        self.assertEqual(th.page_description(translated), data["description"])
        self.assertEqual(data["sections"][0]["title"], "オプション")
        self.assertNotIn(">", translated.split('content="', 1)[1].split('"', 1)[0])
        # without a translation, the metadata stays as it is
        self.assertEqual(th.translate_metadata(metadata, {}), metadata)

    def test_still_english_answers_are_rejected(self):
        from doc_builder.translate_model import check_translated

        source = "Use Accelerator to automatically detect an available accelerator for inference."
        with self.assertRaises(ValueError):
            check_translated(source, "Use Accelerator to detect automatically an available accelerator for inference.")
        check_translated(
            source, "Usa Accelerator para detectar automáticamente un acelerador disponible para la inferencia."
        )
        check_translated(source, "Accelerator を使用して、推論に利用できるアクセラレータを自動的に検出します。")

    def test_rate_limits_are_waited_out(self):
        import httpx
        from huggingface_hub import InferenceClient
        from huggingface_hub.errors import HfHubHTTPError

        from doc_builder import translate_model

        limited = httpx.Response(429, headers={"Retry-After": "7"}, request=httpx.Request("POST", "https://x"))
        answer = mock.Mock(choices=[mock.Mock(message=mock.Mock(content="ok"))])
        calls = [HfHubHTTPError("rate limited", response=limited)] * 2 + [answer]
        with (
            mock.patch.object(InferenceClient, "chat_completion", side_effect=calls),
            mock.patch.object(translate_model.time, "sleep") as sleep,
        ):
            self.assertEqual(translate_model._inference_completion("hf_test")([]), "ok")
        self.assertIn(mock.call(7.0), sleep.call_args_list)  # the provider's Retry-After

    def test_failing_provider_falls_back(self):
        import httpx
        from huggingface_hub import InferenceClient
        from huggingface_hub.errors import HfHubHTTPError

        from doc_builder import translate_model

        # what the router answers for a provider its circuit breaker paused
        paused = httpx.Response(503, headers={"Retry-After": "5"}, request=httpx.Request("POST", "https://x"))
        answer = mock.Mock(choices=[mock.Mock(message=mock.Mock(content="ok"))])
        used = []

        def chat_completion(client, **kwargs):
            used.append(client.provider)
            if client.provider == translate_model.PROVIDER:
                raise HfHubHTTPError("paused", response=paused)
            return answer

        with (
            mock.patch.object(InferenceClient, "chat_completion", autospec=True, side_effect=chat_completion),
            mock.patch.object(translate_model.time, "sleep"),
        ):
            complete = translate_model._inference_completion("hf_test")
            self.assertEqual(complete([]), "ok")
            self.assertEqual(complete([]), "ok")  # the run stays on the fallback
        fallback = translate_model.FALLBACK_PROVIDERS[0]
        self.assertEqual(used, [translate_model.PROVIDER] * translate_model.FALLBACK_AFTER + [fallback] * 2)

    def test_run_goes_back_to_first_provider_after_last_fails(self):
        import httpx
        from huggingface_hub import InferenceClient
        from huggingface_hub.errors import HfHubHTTPError

        from doc_builder import translate_model

        try:
            from httpx2 import RemoteProtocolError
        except ImportError:
            from httpx import RemoteProtocolError

        paused = httpx.Response(503, headers={"Retry-After": "5"}, request=httpx.Request("POST", "https://x"))
        answer = mock.Mock(choices=[mock.Mock(message=mock.Mock(content="ok"))])
        used = []

        def chat_completion(client, **kwargs):
            used.append(client.provider)
            if client.provider != translate_model.PROVIDER:
                # what jobs got when a provider closed the connection in the middle of an answer, or sent a broken one
                if used.count(client.provider) % 2:
                    raise RemoteProtocolError("peer closed connection without sending complete message body")
                raise json.JSONDecodeError("Extra data", '{"choices": []} {', 16)
            if used.count(translate_model.PROVIDER) <= translate_model.FALLBACK_AFTER:
                raise HfHubHTTPError("paused", response=paused)
            return answer

        with (
            mock.patch.object(InferenceClient, "chat_completion", autospec=True, side_effect=chat_completion),
            mock.patch.object(translate_model.time, "sleep"),
        ):
            self.assertEqual(translate_model._inference_completion("hf_test")([]), "ok")
        fallbacks = [p for p in translate_model.FALLBACK_PROVIDERS for _ in range(translate_model.FALLBACK_AFTER)]
        self.assertEqual(
            used, [translate_model.PROVIDER] * translate_model.FALLBACK_AFTER + fallbacks + [translate_model.PROVIDER]
        )

    def test_refused_request_keeps_block_in_english(self):
        import httpx
        from huggingface_hub import InferenceClient
        from huggingface_hub.errors import HfHubHTTPError

        from doc_builder import translate_model

        refused = httpx.Response(
            400,
            json={"message": "Prompt has unexpected image tokens."},
            request=httpx.Request("POST", "https://x"),
        )
        answer = mock.Mock(choices=[mock.Mock(message=mock.Mock(content="ok"))])
        error = HfHubHTTPError("bad request", response=refused)
        with mock.patch.object(InferenceClient, "chat_completion", side_effect=[error, answer] + [error] * 30):
            complete = translate_model._inference_completion("hf_test")
            with self.assertRaisesRegex(translate_model.TranslationFailed, "unexpected image tokens"):
                complete([])
            self.assertEqual(complete([]), "ok")
            for _ in range(translate_model.MAX_REFUSED):
                with self.assertRaises(translate_model.TranslationFailed):
                    complete([])
            # a provider that refuses every request stops the run instead of leaving every page in English
            with self.assertRaises(HfHubHTTPError):
                complete([])
