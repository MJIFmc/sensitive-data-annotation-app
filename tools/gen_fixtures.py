#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate deterministic JUnit fixtures for the annotation APP data layer.

The fixtures are *derived* from the three user sample CSVs under
``tools/testdata/`` using :mod:`gen_expected` (an independent Python CSV
reference).  They are committed under ``app/src/test/resources/testdata/`` so
that ``gradle :app:testDebugUnitTest`` can verify the Java implementation
field-by-field and byte-by-byte, without depending on files outside the module.

Generated files
---------------
  content_input_sample.csv     byte copy of tools/testdata/content_input_sample.csv
  rule_input_sample.csv        byte copy of tools/testdata/rule_input_sample.csv
  content_output_sample.csv    byte copy (format reference only, 5 columns mock)
  content_expected.json        Python csv parse result: 28 records x 3 fields
  rule_expected.json           Python csv parse result of the first record: 4 fields
  export_answers.json          deterministic answers used for the byte oracle
  export_expected.csv          expected export bytes (28 rows x 4 fields, CRLF)
  fixtures_manifest.json       sha256 + provenance + answer pattern documentation

Deterministic answers pattern (documented in the manifest, 1/0/null):
    value(i, j) = PATTERN[(i + j) % 3]      with PATTERN = [1, 0, None]
    overrides: row 9  (0-based 8)  -> all null (未答)
               row 27 (0-based 26) -> [1, 0, null] (long-body row, mixed answers)

Usage:
  python3 tools/gen_fixtures.py            # (re)generate fixtures
  python3 tools/gen_fixtures.py --check    # verify committed fixtures are current
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_expected as ge  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.dirname(HERE)
TESTDATA = os.path.join(HERE, "testdata")
FIXTURES = os.path.join(APP_ROOT, "app", "src", "test", "resources", "testdata")

CONTENT_SAMPLE = os.path.join(TESTDATA, "content_input_sample.csv")
RULE_SAMPLE = os.path.join(TESTDATA, "rule_input_sample.csv")
OUTPUT_SAMPLE = os.path.join(TESTDATA, "content_output_sample.csv")

PATTERN = [1, 0, None]
N_QUESTIONS = 3  # rule_input_sample.csv first record has 4 fields -> 3 questions


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_answers(n_rows: int, n_questions: int = N_QUESTIONS):
    """Deterministic answers; see module docstring."""
    answers = [[PATTERN[(i + j) % 3] for j in range(n_questions)]
               for i in range(n_rows)]
    if n_rows > 8:
        answers[8] = [None] * n_questions      # row 9: completely unanswered
    if n_rows > 26:
        answers[26] = [1, 0, None]             # row 27: long body, mixed answers
    return answers


def build_fixtures():
    """Return {relative_path: bytes} for every fixture file."""
    with open(CONTENT_SAMPLE, "rb") as fh:
        content_raw = fh.read()
    with open(RULE_SAMPLE, "rb") as fh:
        rule_raw = fh.read()
    with open(OUTPUT_SAMPLE, "rb") as fh:
        output_raw = fh.read()

    content_rows = ge.parse_all(ge.decode_bytes(content_raw))
    rule_record = ge.parse_first_record(ge.decode_bytes(rule_raw))
    questions = rule_record[1:]
    if len(content_rows) != 28 or any(len(r) != 3 for r in content_rows):
        raise SystemExit("sample content table is not 28 x 3: %r"
                         % ([len(r) for r in content_rows],))
    if len(rule_record) != 4:
        raise SystemExit("sample rule first record is not 4 fields: %r" % (rule_record,))

    answers = build_answers(len(content_rows), len(questions))
    export_expected = ge.build_export(content_rows, questions, answers)

    output_mock = ge.parse_all(ge.decode_bytes(output_raw))
    fixtures = {
        "testdata/content_input_sample.csv": content_raw,
        "testdata/rule_input_sample.csv": rule_raw,
        "testdata/content_output_sample.csv": output_raw,
        "testdata/content_expected.json": _json_bytes(content_rows),
        "testdata/rule_expected.json": _json_bytes(rule_record),
        "testdata/export_answers.json": _json_bytes({"rows": answers}),
        "testdata/export_expected.csv": export_expected,
        "testdata/fixtures_manifest.json": _json_bytes({
            "generated_by": "tools/gen_fixtures.py",
            "note": "Derived from tools/testdata/*.csv via the independent Python "
                    "reference implementation tools/gen_expected.py. Do not hand-edit; "
                    "regenerate with: python3 tools/gen_fixtures.py",
            "source_samples": {
                "content_input_sample.csv": sha256(content_raw),
                "rule_input_sample.csv": sha256(rule_raw),
                "content_output_sample.csv": sha256(output_raw),
            },
            "content_parsed": {
                "records": len(content_rows),
                "columns_per_record": sorted({len(r) for r in content_rows}),
                "sha256_canonical_json": sha256(_json_bytes(content_rows)),
            },
            "rule_parsed": {
                "first_record_fields": len(rule_record),
                "questions": len(questions),
                "record_sha256": sha256(_json_bytes(rule_record)),
            },
            "output_sample_mock": {
                "note": "5-column mock data; NOT a format authority (SPEC.md 用户决策 1)",
                "records": len(output_mock),
                "columns_per_record": sorted({len(r) for r in output_mock}),
            },
            "export_expected": {
                "rows": len(content_rows),
                "columns": 1 + len(questions),
                "bytes": len(export_expected),
                "sha256": sha256(export_expected),
                "line_ending": "CRLF after every record (including the last)",
                "encoding": "UTF-8, no BOM, no header",
            },
            "answer_pattern": {
                "pattern": PATTERN,
                "rule": "value(i,j) = pattern[(i + j) % 3]  (i=0-based row, j=0-based question)",
                "overrides": {
                    "row_9_0based_8": [None, None, None],
                    "row_27_0based_26": [1, 0, None],
                },
                "answers": answers,
            },
        }),
    }
    return fixtures


def _json_bytes(obj) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)
    return (text + "\n").encode("utf-8")


def write_fixtures(fixtures) -> None:
    for rel, data in fixtures.items():
        path = os.path.join(APP_ROOT, "app", "src", "test", "resources", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        old = None
        if os.path.exists(path):
            with open(path, "rb") as fh:
                old = fh.read()
        with open(path, "wb") as fh:
            fh.write(data)
        state = "unchanged" if old == data else ("created" if old is None else "updated")
        print("  %-9s %s (%d bytes, sha256=%s)" % (state, rel, len(data), sha256(data)))


def check_fixtures(fixtures) -> int:
    bad = 0
    for rel, data in fixtures.items():
        path = os.path.join(APP_ROOT, "app", "src", "test", "resources", rel)
        if not os.path.exists(path):
            print("MISSING %s" % rel, file=sys.stderr)
            bad += 1
            continue
        with open(path, "rb") as fh:
            cur = fh.read()
        if cur != data:
            print("STALE   %s (committed %d bytes != generated %d bytes)"
                  % (rel, len(cur), len(data)), file=sys.stderr)
            bad += 1
    if bad == 0:
        print("all %d fixtures are current" % len(fixtures))
        return 0
    print("%d fixture(s) stale/missing; run: python3 tools/gen_fixtures.py" % bad,
          file=sys.stderr)
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="only verify that committed fixtures match the generator")
    args = ap.parse_args(argv)
    fixtures = build_fixtures()
    if args.check:
        return check_fixtures(fixtures)
    print("writing fixtures to %s" % FIXTURES)
    write_fixtures(fixtures)
    exp = fixtures["testdata/export_expected.csv"]
    print("export oracle: %d bytes sha256=%s" % (len(exp), sha256(exp)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
