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
Compare a PR's docstring coverage report with the default branch's, and report only the gaps the PR adds.

Both reports come from `doc-builder build --coverage_report`. In CI, untrusted code builds the PR report, so this
module only reads it as data and uses the standard library only. A record reaches the Markdown output only if its
names look like Python dotted names. The module drops every other record.
"""

import argparse
import json
import re
from pathlib import Path

# Object and argument names as they appear in a report. The comment shows nothing else. Always used with
# `fullmatch`: `$` would let a trailing newline through.
_re_safe_name = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


_MISSING_TEXT = {
    "docstring": "no docstring",
    "summary": "no summary line",
    "returns": "no Returns section",
    "example": "no usage example",
}


def _gaps(record):
    """The gaps of one `gaps` entry of a report, as stable strings so two reports can be compared."""
    gaps = {_MISSING_TEXT[m] for m in record.get("missing", []) if m in _MISSING_TEXT}
    for arg in record.get("undocumented_args", []):
        gaps.add(f"`{arg}` missing from Args")
    for arg in record.get("unknown_args", []):
        gaps.add(f"`{arg}` documented but not in the signature")
    return gaps


def _safe(record):
    names = [record.get("object") or ""]
    names += record.get("undocumented_args", []) + record.get("unknown_args", [])
    return all(isinstance(n, str) and _re_safe_name.fullmatch(n) for n in names)


def _touched(record, changed_files):
    """Whether the PR changed the file defining this object. Without a list of changed files, everything counts."""
    if changed_files is None:
        return True
    source = record.get("source")
    return bool(source) and any(f == source or f.endswith("/" + source) for f in changed_files)


def diff_reports(base, head, changed_files=None):
    """
    The gaps `head` has that `base` doesn't, limited to objects defined in `changed_files`.

    The baseline is the default branch's last build. Without the limit, the diff would blame the PR for gaps added
    there after the PR branched.

    Returns:
        `dict`: `new_gaps` (a list of `{"object", "gaps"}`), `fixed` (gaps of changed objects that the PR closes),
        and `skipped` (records dropped because a name was not a plain Python name).
    """
    base_objects = {o["object"]: o for o in base.get("gaps", [])}
    head_gap_names = {o["object"] for o in head.get("gaps", [])}
    head_complete = set(head.get("index", {}).get("complete_objects", []))
    new_gaps, fixed, skipped = [], 0, 0

    for record in head.get("gaps", []):
        if not _touched(record, changed_files):
            continue
        if not _safe(record):
            skipped += 1
            continue
        head_gaps = _gaps(record)
        base_record = base_objects.get(record["object"], {})
        base_gaps = _gaps(base_record)
        # An object with no docstring gets no other check, so whatever is still missing once the PR adds one (an
        # example, an argument) was missing before too: it isn't new.
        added = [] if "docstring" in base_record.get("missing", []) else sorted(head_gaps - base_gaps)
        if added:
            new_gaps.append({"object": record["object"], "gaps": added})
        # Likewise, deleting a docstring drops its other checks without closing them.
        if "docstring" not in record.get("missing", []):
            fixed += len(base_gaps - head_gaps)

    # Reports only list objects with gaps. A gap closes when its object is complete in `head`. An object that the PR
    # removed or stopped documenting closed nothing.
    for name, record in base_objects.items():
        if name not in head_gap_names and name in head_complete and _touched(record, changed_files):
            fixed += len(_gaps(record))

    return {"new_gaps": sorted(new_gaps, key=lambda g: g["object"]), "fixed": fixed, "skipped": skipped}


def render_markdown(diff, max_items=15):
    """
    The PR comment section for a diff, or an empty string when the PR changes nothing about coverage, so the comment
    stays as it is for most PRs.
    """
    lines = []
    count = len(diff["new_gaps"])
    if count:
        lines.append(f"**Docstring coverage:** this PR adds gaps to {count} object(s) it changes.")
        items = [f"- `{g['object']}`: {'; '.join(g['gaps'])}" for g in diff["new_gaps"]]
        lines += items[:max_items]
        if len(items) > max_items:
            lines.append(f"- … and {len(items) - max_items} more")
    if diff["fixed"]:
        lines.append(("" if count else "**Docstring coverage:** ") + f"this PR closes {diff['fixed']} gap(s).")
    return "\n".join(lines)


def read_changed_files(path):
    """One repository-relative path per line; blank lines and lines that aren't plain paths are ignored."""
    files = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and re.match(r"^[A-Za-z0-9_./-]+$", line) and ".." not in line:
            files.append(line)
    return files


def load_report(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def add_arguments(parser):
    parser.add_argument("base", type=str, help="Coverage report of the default branch (`--coverage_report`).")
    parser.add_argument("head", type=str, help="Coverage report of the PR.")
    parser.add_argument(
        "--changed_files",
        type=str,
        default=None,
        help="File listing the PR's changed files, one per line. Only objects defined in them are compared.",
    )
    parser.add_argument("--max_items", type=int, default=15, help="Most gaps to list in the Markdown output.")
    parser.add_argument("--json", action="store_true", help="Print the diff as JSON instead of Markdown.")
    return parser


def run(args):
    changed_files = read_changed_files(args.changed_files) if args.changed_files else None
    diff = diff_reports(load_report(args.base), load_report(args.head), changed_files=changed_files)
    output = json.dumps(diff, indent=2) if args.json else render_markdown(diff, max_items=args.max_items)
    # Print nothing when coverage didn't change, so CI can test for an empty file.
    if output:
        print(output)


if __name__ == "__main__":
    # Runnable as a plain script, so CI can use it from a checkout of doc-builder without installing anything.
    run(add_arguments(argparse.ArgumentParser("Docstring coverage diff")).parse_args())
