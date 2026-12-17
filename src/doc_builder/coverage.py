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
"""
Docstring completeness scoring for autodoc'd objects.

The checks follow the completeness evaluator of DocAgent (https://github.com/facebookresearch/DocAgent, MIT), rewritten
for the Hugging Face docstring format. A check only runs when it applies: a function that returns nothing needs no
`Returns:`. The score is the fraction of checks that pass. The signature comes from `inspect`, so the score is for the
docstring users see, after decorators such as `@auto_docstring` fill it in.

Collection is off by default. `build_doc(..., coverage_report=path)` turns it on for one build and writes a JSON
report.
"""

import ast
import inspect
import json
import re
import sys
import textwrap
from pathlib import Path

from .utils import get_doc_config

# The headers match the ones `convert_rst_to_mdx` renders (`_re_args` as a parameter list, `_re_returns`), so `Params:`
# counts and `Kwargs:` or `Args :` don't: the page shows those as plain text.
_re_section = re.compile(
    r"^(\s*)(Args?|Arguments?|Params?|Parameters?|Attributes?|Returns?|Yields?|Raises?|Examples?):\s*$"
)
# The name at the start of an Args entry, either ``name (`type`, *optional*):`` or `name:`. Allows `*args`/`**kwargs`.
_re_arg_entry = re.compile(r"^\s*\**([A-Za-z_][A-Za-z0-9_]*)\s*(\(|:)")

_SECTION_ALIASES = {
    "Arg": "Args",
    "Argument": "Args",
    "Arguments": "Args",
    "Param": "Args",
    "Params": "Args",
    "Parameter": "Args",
    "Parameters": "Args",
    "Attribute": "Attributes",
    "Return": "Returns",
    "Yield": "Returns",
    "Yields": "Returns",
    "Raise": "Raises",
    "Example": "Examples",
}


def parse_sections(docstring):
    """
    Split a docstring into its leading description and its named sections.

    Returns:
        `tuple[list[str], dict[str, list[str]]]`: The lines before the first section, and a mapping from section
        name (normalized, so `Arguments:` becomes `Args`) to the lines of that section.
    """
    lines = inspect.cleandoc(docstring).split("\n")
    intro, sections = [], {}
    current, section_indent = None, 0
    for line in lines:
        match = _re_section.match(line)
        if match is not None:
            current = _SECTION_ALIASES.get(match.group(2), match.group(2))
            section_indent = len(match.group(1))
            sections.setdefault(current, [])
            continue
        if current is None:
            intro.append(line)
        elif line.strip() and len(line) - len(line.lstrip()) <= section_indent:
            # Dedented text ends the section. Config docstrings put a usage example after `Args:` this way, with no
            # `Examples:` header.
            current = None
            intro.append(line)
        else:
            sections[current].append(line)
    return intro, sections


def documented_arg_names(arg_lines):
    """Names of the arguments listed in an `Args:` section, taken from its least-indented entries."""
    entries = [line for line in arg_lines if line.strip()]
    if not entries:
        return set()
    indent = min(len(line) - len(line.lstrip()) for line in entries)
    names = set()
    for line in entries:
        if len(line) - len(line.lstrip()) != indent:
            continue
        match = _re_arg_entry.match(line)
        if match is not None:
            names.add(match.group(1))
    return names


def signature_params(obj):
    """
    The parameters a user passes to `obj`, without `self`/`cls`. Returns `(names, accepts_kwargs)`, or `(None, False)`
    when `obj` has no readable signature (some builtins and C extensions).
    """
    try:
        signature = inspect.signature(obj)
    except (TypeError, ValueError):
        return None, False
    names, accepts_kwargs = [], False
    for name, param in signature.parameters.items():
        if name in ("self", "cls"):
            continue
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            accepts_kwargs = True
        elif param.kind is not inspect.Parameter.VAR_POSITIONAL:
            names.append(name)
    return names, accepts_kwargs


def returns_value(func):
    """
    Whether `func` returns something other than `None`: a non-`None` return annotation, or a `return <value>` /
    `yield` in its source. `None` when neither can be read.
    """
    try:
        annotation = inspect.signature(func).return_annotation
    except (TypeError, ValueError):
        annotation = inspect.Signature.empty
    if annotation not in (inspect.Signature.empty, None, "None"):
        return True
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    except (OSError, TypeError, SyntaxError, IndentationError):
        return None
    function_node = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))), None)
    if function_node is None:
        return None
    for node in _walk_own_body(function_node):
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                return True
    return False


def _walk_own_body(function_node):
    """Like `ast.walk`, but does not descend into nested functions, lambdas, or classes."""
    stack = list(function_node.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                stack.append(child)


# The methods readers call directly, so they look for a usage example there. `forward` and `__call__` share their
# example with their class (see `example_required`). A library adds its own names through `docstring_coverage` in its
# `_config.py` (see `coverage_settings`).
ENTRY_POINT_METHODS = (
    "__call__",
    "forward",
    "from_pretrained",
    "save_pretrained",
    "push_to_hub",
    "generate",
    "apply_chat_template",
    "encode",
    "decode",
    "batch_decode",
    "train",
    "evaluate",
    "predict",
)

# A class and these methods share one usage example.
_USAGE_METHODS = ("forward", "__call__")

# What a library's `_config.py` can extend, as `docstring_coverage = {...}`. Transformers, for example, adds
# `"base_class_suffixes": ["PreTrainedModel"]`. A library's values add to the defaults and never replace them. Classes
# matching the base class suffixes or prefixes are subclassed, share code, or hold results (`*Output`), so they need no
# usage example of their own.
_SETTING_DEFAULTS = {
    "entry_point_methods": ENTRY_POINT_METHODS,
    "base_class_suffixes": ("Mixin", "Interface", "Output"),
    "base_class_prefixes": ("Base", "Abstract"),
}


def coverage_settings():
    """The example policy for the library being built: the defaults plus what its `_config.py` adds."""
    extra = _configured_settings()
    return {
        key: tuple(default) + (_setting_names(extra.get(key, ())) or ()) for key, default in _SETTING_DEFAULTS.items()
    }


def _configured_settings():
    extra = getattr(get_doc_config(), "docstring_coverage", None) or {}
    return extra if isinstance(extra, dict) else {}


def _setting_names(value):
    """
    A configured value as a tuple of names, or `None` when it isn't a name or a list of names. A single string is one
    name: `"Output"` must not become the suffixes `"O"`, `"u"`, ...
    """
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple, set, frozenset)) and all(isinstance(v, str) for v in value):
        return tuple(value)
    return None


def unknown_setting_keys():
    """The keys of `docstring_coverage` in `_config.py` that `coverage_settings` ignores, such as a typo."""
    return sorted(set(_configured_settings()) - set(_SETTING_DEFAULTS))


def invalid_setting_keys():
    """The keys of `docstring_coverage` in `_config.py` whose value `coverage_settings` ignores (not a list of names)."""
    extra = _configured_settings()
    return sorted(key for key in _SETTING_DEFAULTS if key in extra and _setting_names(extra[key]) is None)


def example_required(obj, object_name):
    """
    Whether the docstring of `obj` must contain an `Examples:` section (or a fenced code block) to be complete.

    An example is required where readers (and agents) look for one before using an object:

    - top-level functions, such as `pipeline`;
    - entry point methods (see `ENTRY_POINT_METHODS` and `coverage_settings`), such as `from_pretrained`;
    - classes, except base classes, mixins, and result classes (`*Output`), and except classes that define `forward`
      or `__call__`. Those share one example with that method, and the method passes when either docstring has it
      (`@auto_docstring` puts the examples of Transformers models on `forward`).

    Other methods never need one, so helpers such as `save_vocabulary` don't lower the score.

    Args:
        obj: The class, function, or method being documented.
        object_name (`str`): Its dotted name as written in the `[[autodoc]]` directive, for example `BertModel` or
            `BertModel.forward`.
    """
    settings = coverage_settings()
    if inspect.isclass(obj):
        name = obj.__name__
        if issubclass(obj, BaseException) or inspect.isabstract(obj):
            return False
        if name.endswith(settings["base_class_suffixes"]) or name.startswith(settings["base_class_prefixes"]):
            return False
        return not _defines_in_package(obj, _USAGE_METHODS)

    if not callable(obj):
        return False
    # A method's qualified name is `Class.method`, and a top-level function's is its bare name.
    if "." not in getattr(obj, "__qualname__", ""):
        return True
    return object_name.rsplit(".", 1)[-1] in settings["entry_point_methods"]


def _has_example(docstring):
    if not docstring:
        return False
    return "Examples" in parse_sections(docstring)[1] or "```" in docstring


def _owner_class(func):
    """The class that defines the method `func`, found from its qualified name, or `None`."""
    qualname = getattr(func, "__qualname__", "")
    if "." not in qualname or "<locals>" in qualname:
        return None
    owner = sys.modules.get(getattr(func, "__module__", None))
    for part in qualname.split(".")[:-1]:
        owner = getattr(owner, part, None)
    return owner if inspect.isclass(owner) else None


def _defines_in_package(cls, method_names):
    """
    Whether `cls`, or a base class from the same top-level package, defines one of `method_names`. Bases from other
    packages don't count: every `torch.nn.Module` has a `forward`, but only the package's own one is documented.
    """
    package = cls.__module__.split(".")[0]
    for klass in cls.__mro__:
        if klass.__module__.split(".")[0] != package:
            continue
        if any(name in vars(klass) for name in method_names):
            return True
    return False


def evaluate_docstring(obj, object_name, docstring, is_property=False):
    """
    Score one docstring. Each check that applies is a boolean, named after what the docstring is missing when it
    fails (`docstring`, `summary`, `args`, `returns`, `example`), and `score` is the fraction that pass.

    Args:
        obj: The class, function, or method being documented. For a property, its getter.
        object_name (`str`): Its dotted name as written in the `[[autodoc]]` directive.
        docstring (`str`): The docstring to score.
        is_property (`bool`, *optional*, defaults to `False`):
            Whether `obj` is the getter of a property. A property's docstring describes the value itself, so it
            needs no `Returns:` section.

    Returns:
        `dict`: `score`, the `checks` that ran, `undocumented_args` (in the signature, missing from `Args:`), and
        `unknown_args` (listed in `Args:` but not in the signature, which usually means the docstring is out of date).
    """
    checks = {}
    record = {"undocumented_args": [], "unknown_args": []}
    if not docstring or not docstring.strip():
        return {"score": 0.0, "checks": {"docstring": False}, **record}

    intro, sections = parse_sections(docstring)
    checks["summary"] = any(line.strip() for line in intro)

    is_class = inspect.isclass(obj)
    params, accepts_kwargs = signature_params(obj)
    # Every name in the signature, `*input_tensors` included, so documenting a variadic argument is never "unknown".
    all_params = set(inspect.signature(obj).parameters) if params is not None else set()
    if params and is_class:
        # Only require the arguments this class adds. The base class documents the inherited ones, and subclass
        # docstrings point to it ("Read the documentation from [`PreTrainedConfig`]").
        inherited = set()
        for base in obj.__mro__[1:]:
            if base is not object:
                inherited.update(signature_params(base)[0] or [])
        params = [p for p in params if p not in inherited]
    if params:
        documented_args = documented_arg_names(sections.get("Args", []))
        documented = set(documented_args)
        if is_class:
            # Dataclasses and configs often document constructor arguments under `Attributes:`.
            documented |= documented_arg_names(sections.get("Attributes", []))
        record["undocumented_args"] = [p for p in params if p not in documented]
        checks["args"] = not record["undocumented_args"]
        if not accepts_kwargs:
            # Only `Args:` lists what the caller passes. `Attributes:` may also list what the object sets itself
            # (`Discussion.url`), so its names are never unknown.
            record["unknown_args"] = sorted(documented_args - all_params - {"args", "kwargs"})

    if not is_class and not is_property and callable(obj) and returns_value(obj):
        checks["returns"] = "Returns" in sections

    if example_required(obj, object_name):
        has_example = _has_example(docstring)
        if not has_example and object_name.rsplit(".", 1)[-1] in _USAGE_METHODS:
            # A class and its `forward`/`__call__` share one usage example, and either docstring may hold it. Models
            # put it on `forward`, logits processors on the class.
            owner = _owner_class(obj)
            has_example = owner is not None and _has_example(owner.__doc__)
        checks["example"] = has_example

    score = sum(checks.values()) / len(checks)
    return {"score": round(score, 3), "checks": checks, **record}


class CoverageCollector:
    """Collects one record per autodoc'd object."""

    def __init__(self, package_name=None):
        # `[[autodoc]] transformers.BertModel` and `[[autodoc]] BertModel` name the same object.
        self.prefix = f"{package_name}." if package_name else None
        self.objects = {}
        # Objects whose scoring raised. Coverage must never stop the docs build, so the report lists them instead.
        self.errors = []
        unknown = unknown_setting_keys()
        if unknown:
            print(
                f"Warning: ignoring unknown `docstring_coverage` key(s) in _config.py: {unknown}. "
                f"Supported keys: {sorted(_SETTING_DEFAULTS)}."
            )
        invalid = invalid_setting_keys()
        if invalid:
            print(
                f"Warning: ignoring `docstring_coverage` key(s) in _config.py whose value is not a list of names: "
                f"{invalid}."
            )

    def _key(self, object_name):
        return object_name.removeprefix(self.prefix) if self.prefix else object_name

    def _record_error(self, name, error):
        self.errors.append({"object": name, "error": f"{type(error).__name__}: {error}"})

    def record_object(self, obj, object_name, page, docstring, skipped_reason=None, is_property=False):
        key = self._key(object_name)
        if key in self.objects:
            if page not in self.objects[key]["pages"]:
                self.objects[key]["pages"].append(page)
            return
        entry = {"object": key, "source": source_path(obj), "pages": [page]}
        if skipped_reason is not None:
            entry["skipped"] = skipped_reason
        else:
            try:
                entry.update(evaluate_docstring(obj, object_name, docstring, is_property=is_property))
            except Exception as error:
                self._record_error(key, error)
                entry["skipped"] = "error"
        self.objects[key] = entry

    def report(self):
        """The summary counts, then only the objects with at least one gap. Complete objects are counted, not listed."""
        scored = [o for o in self.objects.values() if "score" in o]
        gaps = sorted((g for g in map(_gap_entry, scored) if g), key=lambda g: g["object"])
        return {
            "summary": {
                "objects": len(self.objects),
                "scored": len(scored),
                "skipped": len(self.objects) - len(scored),
                "complete": sum(1 for o in scored if o["score"] == 1.0),
                "with_gaps": len(gaps),
                "mean_score": round(sum(o["score"] for o in scored) / len(scored), 3) if scored else None,
                "missing_docstring": sum(1 for o in scored if o["checks"].get("docstring") is False),
                "with_undocumented_args": sum(1 for o in scored if o["undocumented_args"]),
                "with_unknown_args": sum(1 for o in scored if o["unknown_args"]),
                "missing_example": sum(1 for o in scored if o["checks"].get("example") is False),
                "scoring_errors": len(self.errors),
            },
            "gaps": gaps,
            "errors": self.errors,
            # For `doc-builder coverage-diff`, not for reading. It tells a closed gap apart from a removed object.
            "index": {"complete_objects": sorted(o["object"] for o in scored if o["score"] == 1.0)},
        }

    def write(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.report(), indent=2), encoding="utf-8")
        return path


def _gap_entry(record):
    """What one scored object is missing, or `None` when nothing is."""
    missing = [check for check, passed in record["checks"].items() if not passed]
    if not missing and not record["unknown_args"]:
        return None
    entry = {"object": record["object"], "source": record["source"], "pages": record["pages"], "missing": missing}
    if record["undocumented_args"]:
        entry["undocumented_args"] = record["undocumented_args"]
    if record["unknown_args"]:
        entry["unknown_args"] = record["unknown_args"]
    return entry


def source_path(obj):
    """
    The file defining `obj`, relative to the directory holding its top-level package, for example
    `transformers/models/bert/modeling_bert.py`. A PR's changed files (`src/transformers/...`) end with this path
    whatever the repository layout. `None` when the source can't be found (builtins, C extensions).
    """
    try:
        # Decorators such as `@deprecate_kwarg` wrap methods, and `functools.wraps` keeps the original in `__wrapped__`.
        path = Path(inspect.getsourcefile(inspect.unwrap(obj))).resolve()
        top_package = sys.modules[obj.__module__.split(".")[0]]
        root = Path(top_package.__file__).resolve().parent.parent
        return path.relative_to(root).as_posix()
    except (TypeError, AttributeError, KeyError, ValueError):
        return None


# The collector for the build in progress, or `None` when coverage is off.
_active_collector = None


def start_collecting(package_name=None):
    global _active_collector
    _active_collector = CoverageCollector(package_name)


def stop_collecting():
    global _active_collector
    collector, _active_collector = _active_collector, None
    return collector


def active_collector():
    return _active_collector
