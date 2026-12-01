#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent Python reference implementation of the annotation APP's CSV contract.

This module is the *test oracle* for the Android app: it re-implements import
parsing + export serialisation with the Python standard library only (``csv``),
completely independently from the Java code, so that exported files can be
compared byte-for-byte.  See SPEC.md §5.1 / §5.2 / §7.

Contract recap (SPEC.md §5):
  * content table: exactly 3 columns, N rows (all rows are data, no filtering).
  * rule table:    A column placeholder ignored; only the FIRST record is used;
                   questions = record[1:]; second and later records ignored.
  * export:        no header, no BOM, UTF-8, CRLF after EVERY record;
                   fields = [seq] + answers; answer 1/0/empty;
                   minimal RFC4180 quoting (only when field contains , " CR LF;
                   inner " doubled).

Usage examples
--------------
  # all answers empty (useful as a structural oracle)
  python3 tools/gen_expected.py --content tools/testdata/content_input_sample.csv \
      --rule tools/testdata/rule_input_sample.csv -o /tmp/expected.csv

  # answers from JSON -> print CSV bytes on stdout
  python3 tools/gen_expected.py --content c.csv --rule r.csv \
      --answers answers.json > /tmp/expected.csv

  # byte-compare an exported file against the oracle (exit 0/1)
  python3 tools/gen_expected.py --content c.csv --rule r.csv \
      --answers answers.json --verify docs/artifacts/export_pulled.csv

  # built-in unit tests of this reference implementation
  python3 tools/gen_expected.py --self-test

Answers JSON accepted formats (all 1/0/null permitted, null/omitted = 未答):
  {"rows": [[1, 0, null], [null, null, 1], ...]}
  {"NO-1003": [1, 0, null], ...}            # keyed by content-table A column
  {"1": [1, 0, null], ...}                  # keyed by 1-based row number
  [[1, 0, null], ...]                       # plain list

Exit codes: 0 ok / byte-identical, 1 verification mismatch, 2 usage/data error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys

__version__ = "1.0"

# UTF BOM byte sequences (SPEC.md §5.1)
BOM_UTF8 = b"\xef\xbb\xbf"
BOM_UTF16LE = b"\xff\xfe"
BOM_UTF16BE = b"\xfe\xff"

ERR_INVALID_ENCODING = "文件不是有效的 UTF-8/UTF-16 文本"


class DataError(Exception):
    """Invalid input data (bad encoding / bad CSV / bad answers JSON)."""


# ---------------------------------------------------------------------------
# decoding (mirror of CsvParser.decode)
# ---------------------------------------------------------------------------
def decode_bytes(raw: bytes) -> str:
    """Decode table bytes: strip UTF-8 BOM, honour UTF-16LE/BE BOM, else UTF-8.

    Raises DataError with the exact Chinese message pinned by SPEC.md §5.1 when
    the payload is not valid text.
    """
    if raw is None:
        raise DataError("字节为空（None）")
    try:
        if raw.startswith(BOM_UTF16LE):
            # strict decoding; an odd byte count raises UnicodeDecodeError
            return raw[len(BOM_UTF16LE):].decode("utf-16-le", errors="strict")
        if raw.startswith(BOM_UTF16BE):
            return raw[len(BOM_UTF16BE):].decode("utf-16-be", errors="strict")
        if raw.startswith(BOM_UTF8):
            raw = raw[len(BOM_UTF8):]
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise DataError(ERR_INVALID_ENCODING) from exc


# ---------------------------------------------------------------------------
# parsing (mirror of CsvParser.parseAll / parseFirstRecord)
# ---------------------------------------------------------------------------
def _csv_error_to_data_error(exc: Exception) -> DataError:
    return DataError("CSV 格式错误：%s" % (exc,))


def parse_all(text: str) -> "list[list[str]]":
    """RFC4180 parse every record; completely empty physical lines are ignored."""
    if text is None:
        raise DataError("文本为空（None）")
    if text == "":
        return []
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        return [rec for rec in reader if rec]
    except csv.Error as exc:
        raise _csv_error_to_data_error(exc) from exc


def parse_first_record(text: str) -> "list[str]":
    """Parse only the first non-empty record and stop (rule table contract)."""
    if text is None:
        raise DataError("文本为空（None）")
    if text == "":
        return []
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        for rec in reader:
            if rec:  # ignore completely empty leading physical lines
                return rec
        return []
    except csv.Error as exc:
        raise _csv_error_to_data_error(exc) from exc


# ---------------------------------------------------------------------------
# export (mirror of CsvExporter.build)
# ---------------------------------------------------------------------------
def quote_field(value: str) -> str:
    """RFC4180 minimal quoting, exactly as required by SPEC.md §5.2."""
    if any(ch in value for ch in ',"\r\n'):
        return '"' + value.replace('"', '""') + '"'
    return value


def _answer_text(value) -> str:
    if value is None:
        return ""
    if value is True or value is False:  # JSON booleans are not valid answers
        raise DataError("答案必须是 1 / 0 / null，收到布尔值 %r" % (value,))
    if isinstance(value, int) and value in (0, 1):
        return str(value)
    raise DataError("答案必须是 1 / 0 / null，收到 %r" % (value,))


def build_export(content_rows: "list[list[str]]",
                 questions: "list[str]",
                 answers: "list[list]") -> bytes:
    """Build the export CSV bytes.

    content_rows: parsed content table (each row >= 1 field; field[0] is seq)
    questions:    rule record[1:] (only used for width validation)
    answers:      len == len(content_rows); answers[i] length == len(questions);
                  values in {1, 0, None}
    """
    if len(answers) != len(content_rows):
        raise DataError("答案行数 %d != 内容表行数 %d"
                        % (len(answers), len(content_rows)))
    out = io.StringIO(newline="")
    for row_idx, (row, ans) in enumerate(zip(content_rows, answers)):
        if len(ans) != len(questions):
            raise DataError("第 %d 行答案数 %d != 小题数 %d"
                            % (row_idx + 1, len(ans), len(questions)))
        seq = row[0] if row else ""
        fields = [seq] + [_answer_text(v) for v in ans]
        out.write(",".join(quote_field(f) for f in fields))
        out.write("\r\n")
    return out.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# answers JSON loading
# ---------------------------------------------------------------------------
def _coerce_answer_list(raw, where: str) -> "list":
    if not isinstance(raw, list):
        raise DataError("%s：答案应为数组" % where)
    out = []
    for v in raw:
        if v is None:
            out.append(None)
        elif isinstance(v, bool):
            raise DataError("%s：答案不能是布尔值 %r" % (where, v))
        elif isinstance(v, int) and v in (0, 1):
            out.append(v)
        else:
            raise DataError("%s：答案只能是 1/0/null，收到 %r" % (where, v))
    return out


def load_answers(path: str, content_rows: "list[list[str]]",
                 questions: "list[str]") -> "list[list]":
    """Load the answers JSON and normalise it to a rows-major list of lists."""
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError("答案 JSON 解析失败：%s" % (exc,)) from exc

    n_rows, n_q = len(content_rows), len(questions)

    if isinstance(doc, list):  # plain rows-major list
        rows = doc
    elif isinstance(doc, dict) and "rows" in doc:
        rows = doc["rows"]
        if not isinstance(rows, list):
            raise DataError("答案 JSON 的 rows 字段应为数组")
    elif isinstance(doc, dict):
        seqs = [r[0] if r else "" for r in content_rows]
        unique_seq = len(set(seqs)) == len(seqs)
        if unique_seq and doc and all(k in seqs for k in doc):
            index = {s: i for i, s in enumerate(seqs)}
            rows = [None] * n_rows
            for key, val in doc.items():
                rows[index[key]] = val
        elif doc and all(str(k).isdigit() and 1 <= int(k) <= n_rows for k in doc):
            rows = [None] * n_rows
            for key, val in doc.items():
                rows[int(key) - 1] = val
        else:
            raise DataError("无法识别答案 JSON 的键：既不是内容表 A 列值，"
                            "也不是 1..%d 的行号" % n_rows)
    else:
        raise DataError("答案 JSON 顶层应为数组或对象")

    normalised = []
    for i in range(n_rows):
        val = rows[i] if i < len(rows) else None
        if val is None:  # entire row omitted -> all unanswered
            val = [None] * n_q
        normalised.append(_coerce_answer_list(val, "第 %d 行" % (i + 1)))
    return normalised


# ---------------------------------------------------------------------------
# byte comparison
# ---------------------------------------------------------------------------
def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def describe_diff(expected: bytes, actual: bytes) -> str:
    """Return a human-readable first-difference report (empty string if equal)."""
    if expected == actual:
        return ""
    limit = min(len(expected), len(actual))
    off = limit
    for i in range(limit):
        if expected[i] != actual[i]:
            off = i
            break
    # map byte offset to (record number, field) for friendlier diagnostics
    head = expected[:off]
    rec_no = head.count(b"\r\n") + 1
    line_start = head.rfind(b"\r\n") + 2
    col = off - line_start
    exp_chunk = expected[max(0, off - 40):off + 60]
    act_chunk = actual[max(0, off - 40):off + 60]
    lines = [
        "导出文件与期望不一致",
        "  期望大小=%d 字节 sha256=%s" % (len(expected), _sha256(expected)),
        "  实际大小=%d 字节 sha256=%s" % (len(actual), _sha256(actual)),
        "  首个差异: 字节偏移 %d (记录 %d, 该记录内字节偏移 %d)" % (off, rec_no, col),
        "  期望片段(repr): %r" % (exp_chunk,),
        "  实际片段(repr): %r" % (act_chunk,),
    ]
    if len(expected) != len(actual):
        lines.append("  大小不同：期望 %d vs 实际 %d（可能是末行 CRLF / BOM / 行数问题）"
                     % (len(expected), len(actual)))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# self-test (validates the oracle itself; no device needed)
# ---------------------------------------------------------------------------
def _expect(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def self_test() -> int:  # noqa: C901 - a flat list of tiny assertions is fine
    ok = 0

    # --- decode -----------------------------------------------------------
    _expect(decode_bytes(b"a,b\r\n") == "a,b\r\n", "utf8 plain")
    _expect(decode_bytes(BOM_UTF8 + "中文".encode("utf-8")) == "中文", "utf8 bom strip")
    _expect(decode_bytes(BOM_UTF16LE + "甲,乙".encode("utf-16-le")) == "甲,乙", "utf16le")
    _expect(decode_bytes(BOM_UTF16BE + "甲,乙".encode("utf-16-be")) == "甲,乙", "utf16be")
    _expect(decode_bytes(b"abc") == "abc", "utf8 no bom")
    for bad in (b"a\xffb", b"\xff\xfd\x00"):
        try:
            decode_bytes(bad)
        except DataError as exc:
            _expect(str(exc) == ERR_INVALID_ENCODING, "invalid utf8 message: %s" % exc)
        else:
            raise AssertionError("invalid utf8 should raise: %r" % (bad,))
    ok += 1

    # --- parse ------------------------------------------------------------
    _expect(parse_all("") == [], "empty text")
    _expect(parse_all("a,b\r\n") == [["a", "b"]], "trailing crlf no extra record")
    _expect(parse_all("a,b\nc,d\n\n") == [["a", "b"], ["c", "d"]], "blank lines ignored")
    _expect(parse_all('"a,b","c""d","e\nf"') == [["a,b", 'c"d', "e\nf"]],
            "quoted comma/dquote/newline")
    _expect(parse_all("a,b\r\nc,d") == [["a", "b"], ["c", "d"]], "mixed crlf/lf")
    for bad in ('a,"unclosed', '"a"x,b', 'a,"b"x'):
        try:
            parse_all(bad)
        except DataError:
            pass
        else:
            raise AssertionError("bad csv should raise: %r" % (bad,))
    _expect(parse_first_record("A,B,C,D\r\njunk,\"unclosed\r\nmore") == ["A", "B", "C", "D"],
            "first record only")
    _expect(parse_first_record("") == [], "first record empty text")
    ok += 1

    # --- export -----------------------------------------------------------
    content = [["NO-1", "t", "b"], ["a,b", "t", "b"], ['he said "hi"', "", ""],
               ["", "", ""], ["l1\nl2", "", ""]]
    questions = ["q1", "q2"]
    answers = [[1, 0], [None, 1], [0, None], [None, None], [1, None]]
    expected = ('NO-1,1,0\r\n'
                '"a,b",,1\r\n'
                '"he said ""hi""",0,\r\n'
                ',,\r\n'
                '"l1\nl2",1,\r\n').encode("utf-8")
    got = build_export(content, questions, answers)
    _expect(got == expected, "export bytes:\n%r\n!=\n%r" % (got, expected))
    _expect(b"\r\n" in got and got.endswith(b"\r\n"), "export ends with crlf")
    try:
        build_export(content, questions, [[1, 0]])
    except DataError:
        pass
    else:
        raise AssertionError("row count mismatch must raise")
    try:
        build_export(content, questions, [[2, 0]] + [[None, None]] * 4)
    except DataError:
        pass
    else:
        raise AssertionError("invalid answer must raise")
    try:
        describe_diff(expected, expected + b"x")
    except AssertionError:
        pass
    _expect(describe_diff(expected, expected) == "", "equal diff empty")
    ok += 1

    # --- answers JSON normalisation --------------------------------------
    import tempfile, os
    rows = [["NO-1", "", ""], ["NO-2", "", ""]]
    qs = ["q1"]
    cases = [
        ({"rows": [[1], [None]]}, [[1], [None]]),
        ({"NO-1": [0]}, [[0], [None]]),
        ({"1": [None], "2": [1]}, [[None], [1]]),
        ([[0], [1]], [[0], [1]]),
    ]
    for doc, want in cases:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                         encoding="utf-8") as fh:
            json.dump(doc, fh)
            tmp = fh.name
        try:
            got_ans = load_answers(tmp, rows, qs)
        finally:
            os.unlink(tmp)
        _expect(got_ans == want, "answers %r -> %r != %r" % (doc, got_ans, want))
    ok += 1

    print("gen_expected self-test: %d groups PASS" % ok)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _read_csv_file(path: str) -> "list[list[str]]":
    with open(path, "rb") as fh:
        raw = fh.read()
    return parse_all(decode_bytes(raw))


def _read_rule_questions(path: str) -> "list[str]":
    with open(path, "rb") as fh:
        raw = fh.read()
    record = parse_first_record(decode_bytes(raw))
    if len(record) < 2:
        raise DataError("规则输入表格首行至少需要 2 列（A 列占位 + 至少一个小题）")
    return record[1:]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Annotation APP export CSV oracle (independent Python reference).")
    ap.add_argument("--content", help="内容输入表格 CSV")
    ap.add_argument("--rule", help="规则输入表格 CSV")
    ap.add_argument("--answers", help="答案 JSON（缺省=全部未答）")
    ap.add_argument("-o", "--out", help="输出期望 CSV 路径（缺省写 stdout）")
    ap.add_argument("--verify", metavar="ACTUAL",
                    help="逐字节比对实际导出文件；相同 exit 0，不同 exit 1")
    ap.add_argument("--quiet", action="store_true", help="不打印 stderr 摘要")
    ap.add_argument("--self-test", action="store_true", help="运行本参考实现的单元测试")
    ap.add_argument("--version", action="version", version="gen_expected " + __version__)
    args = ap.parse_args(argv)

    if args.self_test:
        try:
            return self_test()
        except AssertionError as exc:
            print("gen_expected self-test: FAIL: %s" % (exc,), file=sys.stderr)
            return 1

    if not args.content or not args.rule:
        ap.error("--content 与 --rule 必填（除非 --self-test）")

    try:
        content_rows = _read_csv_file(args.content)
        questions = _read_rule_questions(args.rule)
        if not content_rows:
            raise DataError("内容输入表格为空")
        for i, row in enumerate(content_rows):
            if len(row) != 3:
                raise DataError("内容输入表格第 %d 行列数为 %d，应为 3 列"
                                % (i + 1, len(row)))
        answers = (load_answers(args.answers, content_rows, questions)
                   if args.answers else [[None] * len(questions)
                                         for _ in content_rows])
        expected = build_export(content_rows, questions, answers)
    except (DataError, OSError) as exc:
        print("gen_expected: %s" % (exc,), file=sys.stderr)
        return 2

    if args.verify:
        try:
            with open(args.verify, "rb") as fh:
                actual = fh.read()
        except OSError as exc:
            print("gen_expected: 读取实际文件失败：%s" % (exc,), file=sys.stderr)
            return 2
        diff = describe_diff(expected, actual)
        if diff:
            print(diff, file=sys.stderr)
            return 1
        if not args.quiet:
            print("BYTE-IDENTICAL: %d 字节 sha256=%s"
                  % (len(expected), _sha256(expected)), file=sys.stderr)
        return 0

    if args.out:
        try:
            with open(args.out, "wb") as fh:
                fh.write(expected)
        except OSError as exc:
            print("gen_expected: 写入失败：%s" % (exc,), file=sys.stderr)
            return 2
        if not args.quiet:
            print("已生成期望 CSV：%s（%d 行 × %d 列，%d 字节，sha256=%s）"
                  % (args.out, len(content_rows), len(questions) + 1,
                     len(expected), _sha256(expected)), file=sys.stderr)
    else:
        sys.stdout.buffer.write(expected)
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
