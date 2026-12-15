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

import types
import unittest
from unittest import mock

from doc_builder.coverage import (
    CoverageCollector,
    coverage_settings,
    evaluate_docstring,
    example_required,
    parse_sections,
    source_path,
)
from doc_builder.coverage_diff import diff_reports, render_markdown


def complete(a, b=1):
    """
    Add two numbers.

    Args:
        a (`int`): The first number.
        b (`int`, *optional*, defaults to 1): The second number.

    Returns:
        `int`: The sum.

    Example:

    ```python
    >>> complete(1, 2)
    3
    ```
    """
    return a + b


def stale(a, c):
    """
    Add two numbers.

    Args:
        a (`int`): The first number.
        b (`int`): Renamed to `c` without updating this docstring.
    """
    print(a, c)


def variadic(fn, *tensors):
    """
    Apply `fn`.

    Args:
        fn (`Callable`): The function.
        tensors (`torch.Tensor`): The inputs.
    """


class Base:
    """
    Base.

    Args:
        x (`int`): Documented here.
    """

    def __init__(self, x):
        self.x = x


class Child(Base):
    """
    Child. Read the documentation from [`Base`] for the inherited arguments.

    Args:
        y (`int`): New in the child.

    ```python
    >>> Child(x=1, y=2)
    ```
    """

    def __init__(self, x, y):
        super().__init__(x)
        self.y = y

    def undocumented(self):
        pass

    def _private(self):
        pass


class Runnable:
    @classmethod
    def from_pretrained(cls, name):
        return cls()

    def __call__(self, x):
        return x


class RunnableChild(Runnable):
    pass


class ExampleOnClass:
    """
    Processor whose usage example lives on the class, not on `__call__`.

    ```python
    >>> ExampleOnClass()(1)
    ```
    """

    def __call__(self, x):
        """
        Process `x`.

        Args:
            x (`int`): The input.
        """
        print(x)


class BaseThing:
    pass


class SaveMixin:
    pass


class CustomError(Exception):
    pass


class CoverageTest(unittest.TestCase):
    def test_complete_docstring(self):
        result = evaluate_docstring(complete, "complete", complete.__doc__)
        self.assertEqual(result["score"], 1.0)
        self.assertEqual(result["checks"], {"summary": True, "args": True, "returns": True, "example": True})

    def test_function_without_example_loses_points(self):
        result = evaluate_docstring(stale, "stale", stale.__doc__)
        self.assertIs(result["checks"]["example"], False)

    def test_call_example_can_live_on_class(self):
        result = evaluate_docstring(
            ExampleOnClass.__call__, "ExampleOnClass.__call__", ExampleOnClass.__call__.__doc__
        )
        self.assertIs(result["checks"]["example"], True)

    def test_example_policy(self):
        # Top-level functions and plain classes are entry points.
        self.assertTrue(example_required(complete, "complete"))
        self.assertTrue(example_required(Child, "Child"))
        # Entry-point methods need one; helper methods don't.
        self.assertTrue(example_required(Runnable.from_pretrained, "Runnable.from_pretrained"))
        self.assertTrue(example_required(Runnable.__call__, "Runnable.__call__"))
        self.assertFalse(example_required(Child.undocumented, "Child.undocumented"))
        # A class with `__call__` (or `forward`) documents its usage there, and so does a subclass inheriting it.
        self.assertFalse(example_required(Runnable, "Runnable"))
        self.assertFalse(example_required(RunnableChild, "RunnableChild"))
        # Base classes, mixins, and exceptions never need one.
        self.assertFalse(example_required(BaseThing, "BaseThing"))
        self.assertFalse(example_required(SaveMixin, "SaveMixin"))
        self.assertFalse(example_required(CustomError, "CustomError"))

    def test_missing_docstring(self):
        result = evaluate_docstring(complete, "complete", None)
        self.assertEqual(result["score"], 0.0)
        self.assertEqual(result["checks"], {"docstring": False})

    def test_stale_args(self):
        result = evaluate_docstring(stale, "stale", stale.__doc__)
        self.assertEqual(result["undocumented_args"], ["c"])
        self.assertEqual(result["unknown_args"], ["b"])
        # `print(...)` returns nothing, so no Returns section is required.
        self.assertNotIn("returns", result["checks"])

    def test_variadic_arg_is_not_unknown(self):
        result = evaluate_docstring(variadic, "variadic", variadic.__doc__)
        self.assertEqual(result["unknown_args"], [])

    def test_inherited_args_not_required(self):
        result = evaluate_docstring(Child, "Child", Child.__doc__)
        self.assertEqual(result["undocumented_args"], [])

    def test_params_header_counts_as_args(self):
        def loader(name, revision=None):
            """
            Load something.

            Params:
                name (`str`): The name.
                revision (`str`, *optional*): The revision.
            """

        result = evaluate_docstring(loader, "loader", loader.__doc__)
        self.assertEqual(result["undocumented_args"], [])

    def test_code_block_after_args_ends_section(self):
        _, sections = parse_sections(Child.__doc__)
        self.assertEqual([line.strip() for line in sections["Args"] if line.strip()], ["y (`int`): New in the child."])

    def test_object_recorded_once_across_pages(self):
        collector = CoverageCollector("transformers")
        collector.record_object(stale, "transformers.stale", page="a.md", docstring=stale.__doc__)
        collector.record_object(stale, "stale", page="b.md", docstring=stale.__doc__)
        report = collector.report()
        self.assertEqual(report["summary"]["objects"], 1)
        self.assertEqual(report["gaps"][0]["pages"], ["a.md", "b.md"])

    def test_report_index_lists_complete_objects(self):
        collector = CoverageCollector()
        collector.record_object(complete, "complete", page="a.md", docstring=complete.__doc__)
        self.assertEqual(collector.report()["index"], {"complete_objects": ["complete"]})

    def test_report_lists_only_gaps(self):
        collector = CoverageCollector()
        collector.record_object(complete, "complete", page="a.md", docstring=complete.__doc__)
        collector.record_object(stale, "stale", page="a.md", docstring=stale.__doc__)
        report = collector.report()
        self.assertEqual(report["summary"]["complete"], 1)
        gaps = [{k: v for k, v in g.items() if k != "source"} for g in report["gaps"]]
        self.assertEqual(
            gaps,
            [
                {
                    "object": "stale",
                    "pages": ["a.md"],
                    "missing": ["args", "example"],
                    "undocumented_args": ["c"],
                    "unknown_args": ["b"],
                }
            ],
        )

    def test_library_config_extends_example_policy(self):
        config = types.SimpleNamespace(
            docstring_coverage={"base_class_suffixes": ["Child"], "entry_point_methods": ["undocumented"]}
        )
        with mock.patch("doc_builder.coverage.get_doc_config", return_value=config):
            self.assertFalse(example_required(Child, "Child"))
            self.assertTrue(example_required(Child.undocumented, "Child.undocumented"))
            # Defaults are kept.
            self.assertFalse(example_required(SaveMixin, "SaveMixin"))

    def test_unknown_config_key_warns_and_is_ignored(self):
        config = types.SimpleNamespace(docstring_coverage={"entry_points": ["run"]})
        with mock.patch("doc_builder.coverage.get_doc_config", return_value=config):
            self.assertEqual(coverage_settings()["base_class_suffixes"], ("Mixin", "Interface", "Output"))
            with mock.patch("builtins.print") as printed:
                CoverageCollector()
            self.assertIn("entry_points", printed.call_args[0][0])

    def test_scoring_error_does_not_raise(self):
        collector = CoverageCollector()
        with mock.patch("doc_builder.coverage.evaluate_docstring", side_effect=RuntimeError("boom")):
            collector.record_object(complete, "complete", page="a.md", docstring=complete.__doc__)
        report = collector.report()
        self.assertEqual(report["summary"]["scoring_errors"], 1)
        self.assertEqual(report["errors"][0], {"object": "complete", "error": "RuntimeError: boom"})
        self.assertEqual(report["gaps"], [])

    def test_source_path_is_relative_to_package_root(self):
        self.assertEqual(source_path(CoverageCollector), "doc_builder/coverage.py")


def _record(name, source="pkg/mod.py", missing=(), undocumented=(), unknown=()):
    record = {"object": name, "source": source, "pages": ["p.md"], "missing": list(missing)}
    if undocumented:
        record["undocumented_args"] = list(undocumented)
    if unknown:
        record["unknown_args"] = list(unknown)
    return record


class CoverageDiffTest(unittest.TestCase):
    def setUp(self):
        self.base = {
            "gaps": [
                _record("Model.forward", missing=["args"], undocumented=["x"]),
                _record("Other", source="pkg/other.py", missing=["example"]),
            ],
            "index": {"complete_objects": ["Done"]},
        }

    def test_only_new_gaps_are_reported(self):
        head = {
            "gaps": [
                _record("Model.forward", missing=["args"], undocumented=["x", "y"]),
                _record("Other", source="pkg/other.py", missing=["example"]),
                _record("helper", missing=["docstring"]),
            ]
        }
        diff = diff_reports(self.base, head)
        self.assertEqual(
            diff["new_gaps"],
            [
                {"object": "Model.forward", "gaps": ["`y` missing from Args"]},
                {"object": "helper", "gaps": ["no docstring"]},
            ],
        )

    def test_changed_files_limit_the_diff(self):
        head = {
            "gaps": [
                _record("Model.forward", missing=["args"], undocumented=["x", "y"]),
                _record("New", source="pkg/new.py", missing=["docstring"]),
            ]
        }
        diff = diff_reports(self.base, head, changed_files=["src/pkg/new.py"])
        self.assertEqual([g["object"] for g in diff["new_gaps"]], ["New"])

    def test_fixed_gaps_are_counted(self):
        # `Model.forward` is now complete, so the head report no longer lists it.
        head = {
            "gaps": [_record("Other", source="pkg/other.py", missing=["example"])],
            "index": {"complete_objects": ["Model.forward"]},
        }
        diff = diff_reports(self.base, head)
        self.assertEqual(diff["fixed"], 1)
        self.assertIn("closes 1 gap", render_markdown(diff))

    def test_adding_a_docstring_adds_no_gaps(self):
        # Without a docstring, the base report ran no other check, so the head's remaining gaps aren't new.
        base = {"gaps": [_record("helper", missing=["docstring"])]}
        head = {"gaps": [_record("helper", missing=["example"], undocumented=["x"])]}
        diff = diff_reports(base, head)
        self.assertEqual(diff["new_gaps"], [])
        self.assertEqual(diff["fixed"], 1)
        self.assertEqual(render_markdown(diff), "**Docstring coverage:** this PR closes 1 gap(s).")

    def test_removed_object_closes_nothing(self):
        # `Model.forward` is gone from head entirely (deleted, renamed, or no longer on a page).
        head = {"gaps": [_record("Other", source="pkg/other.py", missing=["example"])], "index": {}}
        self.assertEqual(diff_reports(self.base, head)["fixed"], 0)

    def test_unsafe_names_are_dropped(self):
        head = {"gaps": [_record("x](https://evil.example) `", missing=["docstring"])]}
        diff = diff_reports(self.base, head)
        self.assertEqual(diff["new_gaps"], [])
        self.assertEqual(diff["skipped"], 1)

    def test_no_change_renders_nothing(self):
        self.assertEqual(render_markdown(diff_reports(self.base, self.base)), "")
