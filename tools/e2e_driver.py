#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end driver for the annotation APP on a real emulator (SPEC.md §7).

Drives the installed APK through ``adb`` + ``uiautomator dump`` only (no
instrumentation): imports the two CSVs through the real SAF file picker, answers
questions, navigates / jumps, force-stops and restarts the app, exports through
the SAF create-document picker, pulls the exported file and compares it
**byte-for-byte** with the independent Python oracle (``gen_expected.py``).
Screenshots and JSON results are written to ``docs/screenshots/`` and
``docs/artifacts/`` for the test report.

Prerequisites (owned by Lead):
  * SDK installed at $ANDROID_HOME with platform-tools + build-tools
  * emulator booted (x86_64 API 36) and visible in ``adb devices``
  * APK installed: ``com.mjif.datannotation``

Usage:
  python3 tools/e2e_driver.py                       # all flows
  python3 tools/e2e_driver.py --flows primary       # only the main flow
  python3 tools/e2e_driver.py --flows apk,dynamic,invalid
  python3 tools/e2e_driver.py --series emulator-5554 --apk app-release.apk
  python3 tools/e2e_driver.py --self-test           # no device required

Flows:
  primary  SPEC §7.1–§7.6, §7.9, §7.12 首启导入/卡片原文/答题/跳题状态色/长文/自动保存/导出逐字节/旋转边界/白平衡
  dynamic  SPEC §7.7 动态列数：内容 3 行 × 规则 6 列 → 5 小题导出 6 列；内容 5 行 × 规则 2 列 → 1 小题导出 2 列
  invalid  SPEC §7.8 异常导入：内容 2 列 / 空文件 / 规则 1 列 → 中文错误、不崩溃、不影响已导入槽位
  apk      SPEC §7.10–§7.11 无 native libs / badging / 签名 / 零权限 / v1.1 versionCode=2
  translate        v1.1-R16 本地词典翻译：中→英（第1页/第27页长文）、英→中（合成英文）、弹窗/复制/关闭
  import_annotated v1.1-R17 导入已标注数据：回填/重启保持/4 类错误/取消，答案不变校验
  translate_nmt    v2.0-R18 离线神经翻译：进度框/阶段耗时、译文与 fixtures 逐字一致、
                   第27页长文、取消、英→中；APK 检查含 ORT ABI/NMT 资产/体积

Exit codes: 0 all PASS (SKIP allowed), 1 any FAIL/BLOCKED, 2 setup error.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import gen_expected as ge  # noqa: E402
import ui as uilib  # noqa: E402
import white_balance as wb  # noqa: E402

PKG = "com.mjif.datannotation"
MAIN = "com.mjif.datannotation/.MainActivity"
DOCS = os.path.join(APP_ROOT, "docs")
SHOTS = os.path.join(DOCS, "screenshots")
ARTIFACTS = os.path.join(DOCS, "artifacts")
SYNTH = os.path.join(ARTIFACTS, "synthetic")
REMOTE_DL = "/sdcard/Download"

CONTENT_SAMPLE = os.path.join(HERE, "testdata", "content_input_sample.csv")
RULE_SAMPLE = os.path.join(HERE, "testdata", "rule_input_sample.csv")

WB_THRESHOLD = 3.0  # SPEC §7.9: channel deviation <= 3 %

# status fill colours from SPEC §6.1
STATUS_FILL = {
    "COMPLETE": (0xE3, 0xF2, 0xFD),
    "PARTIAL": (0xE8, 0xF5, 0xE9),
    "NONE": (0xFF, 0xEB, 0xEE),
}
STATUS_TEXT = {"已答完": "COMPLETE", "答了未答完": "PARTIAL", "未答": "NONE"}
STATUS_CN = {"COMPLETE": "已答完", "PARTIAL": "答了未答完", "NONE": "未答"}

QUESTION_STATE_RE = re.compile(r"小题\s*(\d+)\s*答案\s*[:：]\s*(是|否|未答)")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")

# v2.0 神经翻译：期望译文 fixture 目录（由 dev-data 的 tools/nmt_reference.py 生成）
NMT_FIXTURES_DIR = os.path.join(HERE, "nmt-fixtures")
NMT_EXPECTED_DIR = os.path.join(NMT_FIXTURES_DIR, "expected")
NMT_TIMEOUT_SECONDS = 300  # 大模型首次加载/长文翻译较慢
NMT_ONNX_SIZES = {
    "encoder": 52899742,
    "decoder": 60212804,
}
NMT_EXPECTED_ABIS = ["arm64-v8a", "x86_64"]
NMT_APK_MIN_BYTES = 250 * 1024 * 1024
NMT_APK_MAX_BYTES = 270 * 1024 * 1024

# v1.1 翻译 flow 的合成英文内容（2 行 × 3 列；用 2 列规则 → 1 小题）
EN_CONTENT_2ROWS = [
    ["EN-1", "The quick brown fox jumps over the lazy dog",
     "Hello world. This is a simple test."],
    ["EN-2", "Good morning", "How are you today?"],
]
GRID_CELL_RE = re.compile(r"第\s*(\d+)\s*题\s*(已答完|答了未答完|未答)")
PAGE_INDICATOR_RE = re.compile(r"第\s*(\d+)\s*/\s*(\d+)\s*题")
STATE_VALUE = {"是": 1, "否": 0, "未答": None}


class CheckFailure(AssertionError):
    """An E2E assertion failed."""


class SetupError(Exception):
    """Environment is not ready (no device / APK missing)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def sha256_bytes(data: bytes) -> str:
    return ge._sha256(data)


def sha256_file(path: str) -> str:
    with open(path, "rb") as fh:
        return ge._sha256(fh.read())


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_size(path: str):
    """Read PNG IHDR width/height without decoding the pixels."""
    with open(path, "rb") as fh:
        head = fh.read(33)
    if not head.startswith(PNG_SIG):
        raise CheckFailure("不是 PNG: %s" % path)
    width, height = struct.unpack(">II", head[16:24])
    return width, height


def write_csv(path: str, rows) -> str:
    """Write a synthetic CSV with CRLF + minimal quoting (quoted fields allowed)."""
    import csv as _csv
    import io as _io
    buf = _io.StringIO(newline="")
    writer = _csv.writer(buf, lineterminator="\r\n",
                         quoting=_csv.QUOTE_MINIMAL, doublequote=True)
    writer.writerows(rows)
    with open(path, "wb") as fh:
        fh.write(buf.getvalue().encode("utf-8"))
    return path


def load_sample_tables():
    """Parse the two user samples with the independent Python oracle."""
    with open(CONTENT_SAMPLE, "rb") as fh:
        content = ge.parse_all(ge.decode_bytes(fh.read()))
    with open(RULE_SAMPLE, "rb") as fh:
        rule = ge.parse_first_record(ge.decode_bytes(fh.read()))
    if len(content) != 28 or any(len(r) != 3 for r in content):
        raise SetupError("样例内容表不是 28 行×3 列: %r"
                         % ([len(r) for r in content],))
    if len(rule) != 4:
        raise SetupError("样例规则表首行不是 4 字段: %r" % (rule,))
    return content, rule[1:]


def shrink_bounds(bounds, ratio: float = 0.25):
    x1, y1, x2, y2 = bounds
    dx = int((x2 - x1) * ratio)
    dy = int((y2 - y1) * ratio)
    x1, y1, x2, y2 = x1 + dx, y1 + dy, x2 - dx, y2 - dy
    if x2 <= x1 or y2 <= y1:
        return bounds
    return (x1, y1, x2, y2)


def inside(point, bounds) -> bool:
    return bounds[0] <= point[0] <= bounds[2] and bounds[1] <= point[1] <= bounds[3]


def colour_distance(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def classify_status_colour(avg):
    """Return (best_status, distances, margin) for an average cell colour."""
    distances = {status: colour_distance(avg, fill)
                 for status, fill in STATUS_FILL.items()}
    order = sorted(distances.items(), key=lambda kv: kv[1])
    best, best_d = order[0]
    margin = order[1][1] - best_d
    return best, distances, margin


def text_similarity(expected: str, actual: str) -> float:
    """difflib.SequenceMatcher 字符相似度（SPEC v2.0 验收口径：跨平台 ORT ULP 差异允许措辞级不同）。"""
    import difflib
    if expected == actual:
        return 1.0
    if not expected and not actual:
        return 1.0
    if not expected or not actual:
        return 0.0
    return difflib.SequenceMatcher(None, expected, actual, autojunk=False).ratio()


def char_class_ratio(text: str, pattern) -> float:
    """匹配 pattern 的字符数 / 总字符数（按 Unicode code point 计）。"""
    if not text:
        return 0.0
    total = 0
    hit = 0
    for ch in text:
        total += 1
        if pattern.match(ch):
            hit += 1
    return hit / total if total else 0.0


def short(text, limit: int = 160) -> str:
    if text is None:
        return "None"
    text = text.replace("\r", "\\r").replace("\n", "\\n")
    return text if len(text) <= limit else text[:limit] + "…(%d chars)" % len(text)


# ---------------------------------------------------------------------------
# v2.0 NMT fixtures helpers（纯函数，便于 --self-test 覆盖）
# ---------------------------------------------------------------------------
NMT_INPUT_KEYS = ("input", "source", "src", "text", "zh", "en", "原文")
NMT_OUTPUT_KEYS = ("output", "translated", "translation", "target",
                   "expected", "译文")
NMT_DIR_KEYS = ("direction", "dir", "pair", "lang", "direction_label")


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_nmt_expected_cases(directory=None):
    """Load every expected-translation fixture under tools/nmt-fixtures/expected/.

    Tolerates several JSON schemas: a list of cases, {"cases": [...]}, or a
    single case object; input/output fields accept common synonyms.  Returns a
    list of dicts with keys input/output/direction/source.
    """
    directory = directory or NMT_EXPECTED_DIR
    cases = []
    if not os.path.isdir(directory):
        return cases
    for root, _dirs, files in os.walk(directory):
        for name in sorted(files):
            if not name.endswith(".json"):
                continue
            path = os.path.join(root, name)
            try:
                doc = _load_json(path)
            except (OSError, ValueError):
                continue
            items = []
            if isinstance(doc, list):
                items = doc
            elif isinstance(doc, dict) and isinstance(doc.get("cases"), list):
                items = doc["cases"]
            elif isinstance(doc, dict):
                items = [doc]
            for item in items:
                if not isinstance(item, dict):
                    continue
                entry = {"source": os.path.relpath(path, APP_ROOT)}
                if isinstance(item.get("id"), str) and item.get("id").strip():
                    entry["id"] = item["id"]
                for key in NMT_INPUT_KEYS:
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        entry["input"] = value
                        break
                for key in NMT_OUTPUT_KEYS:
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        entry["output"] = value
                        break
                for key in NMT_DIR_KEYS:
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        entry["direction"] = value
                        break
                if "input" in entry and "output" in entry:
                    entry.setdefault("direction", "")
                    cases.append(entry)
    return cases


def nmt_direction_matches(case_direction, prefer):
    if not prefer:
        return True
    d = (case_direction or "").lower()
    p = prefer.lower()
    if p in ("zh_en", "zh-en", "zh→en", "中→英"):
        return any(tok in d for tok in ("zh_en", "zh-en", "zh→en", "中→英", "zh2en", "zh-en"))
    if p in ("en_zh", "en-zh", "en→zh", "英→中"):
        return any(tok in d for tok in ("en_zh", "en-zh", "en→zh", "英→中", "en2zh", "en-zh"))
    return True


def find_nmt_expected(cases, text, prefer_direction=None):
    """Exact-input fixture lookup, preferring the requested direction."""
    candidates = []
    for case in cases:
        if case.get("input") == text:
            candidates.append(case)
    if not candidates:
        norm = text.strip()
        for case in cases:
            if (case.get("input") or "").strip() == norm:
                candidates.append(case)
    if not candidates:
        return None
    for case in candidates:
        if nmt_direction_matches(case.get("direction"), prefer_direction):
            return case
    return candidates[0]


def split_text_to_cards(text):
    """Split a collectPageText() value into the 3 content-table cards.

    MainActivity joins non-blank cards with "\n\n"; inverse split keeps that
    reconstruction exact (extra paragraphs are folded into the body card).
    """
    parts = text.split("\n\n")
    if len(parts) > 3:
        parts = [parts[0], parts[1], "\n\n".join(parts[2:])]
    while len(parts) < 3:
        parts.append("")
    return parts


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
class Runner:
    def __init__(self, serial=None, apk=None, json_path=None, apk_sha256=None):
        self.ui = uilib.UiDevice(serial=serial)
        self.apk = apk
        self.json_path = json_path or os.path.join(ARTIFACTS, "e2e_results.json")
        self.apk_sha256 = (apk_sha256 or "").lower()
        self.content, self.questions = load_sample_tables()
        self.answers = {}  # (page0, q) -> 1/0/None ; missing = None (未答)
        self.results = []
        self._flow = None
        self._aborted = False
        self._cur_rec = None
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        os.makedirs(SHOTS, exist_ok=True)
        os.makedirs(ARTIFACTS, exist_ok=True)
        os.makedirs(SYNTH, exist_ok=True)

    # -- result bookkeeping -----------------------------------------
    def check(self, cond, msg):
        if not cond:
            raise CheckFailure(msg)

    @contextlib.contextmanager
    def flow(self, fid, title):
        rec = {"id": fid, "title": title, "steps": [], "status": "UNKNOWN"}
        self._flow = rec
        self._aborted = False
        print("\n=== FLOW %s: %s ===" % (fid, title))
        try:
            yield rec
        finally:
            steps = rec["steps"]
            fails = sum(1 for s in steps if s["status"] == "FAIL")
            blocked = sum(1 for s in steps if s["status"] == "BLOCKED")
            passed = sum(1 for s in steps if s["status"] == "PASS")
            rec["status"] = ("FAIL" if (fails or blocked)
                             else ("PASS" if passed else "SKIP"))
            rec["counts"] = {"PASS": passed, "FAIL": fails,
                             "BLOCKED": blocked, "SKIP": len(steps) - passed - fails - blocked}
            print("--- FLOW %s => %s (%s)" % (fid, rec["status"], rec["counts"]))
            self.results.append(rec)

    def step(self, sid, title, fn, critical=False):
        rec = {"id": sid, "title": title, "status": "PASS", "detail": "",
               "evidence": [], "data": {}, "duration_s": 0.0}
        if self._aborted:
            rec["status"] = "BLOCKED"
            rec["detail"] = "前置关键步骤失败，本步骤未执行"
            self._flow["steps"].append(rec)
            print("  [BLOCKED] %-28s %s" % (sid, title))
            return rec
        t0 = time.time()
        prev = self._cur_rec
        self._cur_rec = rec
        try:
            fn(rec)
        except CheckFailure as exc:
            rec["status"] = "FAIL"
            rec["detail"] = str(exc)
            self._capture_failure(rec)
        except Exception as exc:  # unexpected
            rec["status"] = "FAIL"
            rec["detail"] = "%s: %s" % (type(exc).__name__, exc)
            rec["data"]["traceback"] = traceback.format_exc()
            self._capture_failure(rec)
        finally:
            self._cur_rec = prev
            rec["duration_s"] = round(time.time() - t0, 2)
        if rec["status"] == "FAIL" and critical:
            self._aborted = True
        self._flow["steps"].append(rec)
        print("  [%s] %-28s %s%s" % (
            rec["status"], sid, title,
            ("  -> " + short(rec["detail"], 300)) if rec["detail"] else ""))
        return rec

    def _capture_failure(self, rec):
        name = "fail_%s" % re.sub(r"[^A-Za-z0-9_]+", "_", rec["id"])
        try:
            self.ui.screenshot(os.path.join(ARTIFACTS, name + ".png"))
            tree = self.ui.dump()
            with open(os.path.join(ARTIFACTS, name + ".xml"), "w",
                      encoding="utf-8") as fh:
                fh.write(tree.xml_text)
            rec["evidence"] += ["docs/artifacts/%s.png" % name,
                                "docs/artifacts/%s.xml" % name]
        except Exception:
            pass
        try:
            cur = self.ui.current_activity()
            rec["data"]["current_activity"] = cur
        except Exception:
            pass

    # -- evidence ---------------------------------------------------
    def shot(self, rec, name) -> str:
        path = os.path.join(SHOTS, name + ".png")
        self.ui.screenshot(path)
        rel = os.path.relpath(path, APP_ROOT)
        rec["evidence"].append(rel)
        return path

    def save_ui(self, rec, name) -> "uilib.UiTree":
        tree = self.ui.dump()
        path = os.path.join(ARTIFACTS, name + ".xml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(tree.xml_text)
        rec["evidence"].append(os.path.relpath(path, APP_ROOT))
        return tree

    def save_text(self, rec, name, text: str) -> str:
        path = os.path.join(ARTIFACTS, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        rec["evidence"].append(os.path.relpath(path, APP_ROOT))
        return path

    def wb_check(self, rec, screenshot: str, label: str):
        res = wb.check_image(screenshot, threshold=WB_THRESHOLD)
        rec["data"].setdefault("white_balance", {})[label] = {
            "image": os.path.relpath(screenshot, APP_ROOT),
            "sum": res["sum"],
            "deviation_percent": res["deviation_percent"],
            "max_deviation_percent": res["max_deviation_percent"],
            "pass": res["pass"],
        }
        self.check(res["pass"],
                   "白平衡超阈值：%s 最大通道偏差 %.2f%% > %.2f%%（ΣRGB=%s）"
                   % (label, res["max_deviation_percent"], WB_THRESHOLD,
                      res["sum"]))
        return res

    # ==================================================================
    # generic UI helpers
    # ==================================================================
    def page_indicator(self, tree=None):
        tree = tree or self.ui.dump()
        node = tree.find_one(rid_contains="tv_page_indicator")
        if node is None:
            return None
        m = PAGE_INDICATOR_RE.search(node.text)
        if not m:
            raise CheckFailure("题号指示器文本格式不可识别: %r" % node.text)
        return (int(m.group(1)), int(m.group(2)))

    def wait_page_ready(self, timeout=30):
        return self.ui.wait_for(
            lambda t: t.find_one(rid_contains="tv_page_indicator"),
            timeout, "主界面题号指示器")

    def wait_on_main(self, timeout=30):
        self.wait_page_ready(timeout)
        return self.page_indicator()

    def wait_page1(self, page1, timeout=15):
        """Wait until the page indicator's first number equals ``page1``."""
        def finder(tree):
            node = tree.find_one(rid_contains="tv_page_indicator")
            if node is None:
                return None
            m = PAGE_INDICATOR_RE.search(node.text)
            if not m or int(m.group(1)) != page1:
                return None
            return node
        self.ui.wait_for(finder, timeout, "页码第 %d 页" % page1)
        return self.page_indicator()

    def cards(self, tree):
        out = {}
        for key in ("card_seq", "card_title", "card_body"):
            node = tree.find_one(rid_contains=key)
            out[key] = None if node is None else node.text
        return out

    def wait_text_contains(self, text, timeout=25):
        return self.ui.wait_for(lambda t: t.find_one(contains=text),
                                timeout, "文本包含 %r" % text)

    def find_text_any(self, tree, labels):
        for label in labels:
            nodes = tree.find(text=label)
            if nodes:
                return nodes[0]
        for label in labels:
            nodes = tree.find(contains=label)
            if nodes:
                return nodes[0]
        return None

    def tap_visible(self, finder, desc, max_attempts=10):
        """Tap a node, scrolling the current screen until its centre is visible.

        uiautomator dumps include off-screen children, and ``input tap`` with a
        y coordinate outside the display is a no-op, so every interactive tap
        goes through this helper.
        """
        size = self.ui.wm_size() or (1080, 2400)
        w, h = size
        top, bottom = int(h * 0.04), int(h * 0.96)
        last = None
        for _ in range(max_attempts):
            tree = self.ui.dump()
            node = finder(tree)
            if node is None:
                self.ui.scroll_vertical(down=True, ratio=0.5)
                time.sleep(0.45)
                continue
            last = node
            if node.width > 0 and node.height > 0 and top <= node.center[1] <= bottom:
                self.ui.tap_node(node)
                return node
            if node.width <= 0 or node.height <= 0:
                time.sleep(0.3)
                continue
            y_before = node.bounds[1]
            self.ui.scroll_vertical(down=node.center[1] > bottom, ratio=0.5)
            time.sleep(0.5)
            n2 = finder(self.ui.dump())
            if (n2 is not None and abs(n2.bounds[1] - y_before) < 5
                    and top <= n2.center[1] <= bottom):
                self.ui.tap_node(n2)
                return n2
        if last is not None and last.width > 0 and last.height > 0:
            x, y = last.center
            self.ui.tap_xy(min(max(x, 2), w - 2), min(max(y, 2), h - 2))
            return last
        raise CheckFailure("无法滚动到可见区域并点击: %s" % desc)

    def question_states(self, tree):
        """Return {1-based question index: value} from contentDescription."""
        out = {}
        for node in tree.nodes:
            m = QUESTION_STATE_RE.search(node.desc)
            if m:
                idx = int(m.group(1))
                out.setdefault(idx, STATE_VALUE[m.group(2)])
        return out

    def question_state_nodes(self, tree):
        out = {}
        for node in tree.nodes:
            m = QUESTION_STATE_RE.search(node.desc)
            if m:
                idx = int(m.group(1))
                out.setdefault(idx, node)
        return out

    def scroll_to_top(self, max_swipes=12):
        """Scroll the current page back to the top (uiautomator only dumps the viewport)."""
        prev = None
        for _ in range(max_swipes):
            tree = self.ui.dump()
            seq = tree.find_one(rid_contains="card_seq")
            y = -1 if seq is None else seq.bounds[1]
            if prev is not None and y == prev and seq is not None:
                return tree
            prev = y
            self.ui.scroll_vertical(down=False, ratio=0.6)
            time.sleep(0.35)
        return self.ui.dump()

    def collect_question_states(self, n_questions, max_swipes=12):
        """Scroll through the page and merge every question's normalised state.

        uiautomator on API 36 only dumps nodes inside the current viewport, so a
        single dump cannot see questions below the fold.  Merge dumps while
        scrolling downwards until all 1..n question states have been seen.
        """
        self.scroll_to_top()
        states = {}
        for _ in range(max_swipes + 1):
            states.update(self.question_states(self.ui.dump()))
            if set(states) >= set(range(1, n_questions + 1)):
                return states
            self.ui.scroll_vertical(down=True, ratio=0.6)
            time.sleep(0.35)
        return states

    def locate_question(self, q_index, max_swipes=14):
        """Return (value, node) of question q_index, scrolling as needed."""
        for phase in (0, 1):
            if phase == 1:
                self.scroll_to_top()
            for _ in range(max_swipes):
                tree = self.ui.dump()
                nodes = self.question_state_nodes(tree)
                if q_index in nodes:
                    return self.question_states(tree)[q_index], nodes[q_index]
                self.ui.scroll_vertical(down=True, ratio=0.6)
                time.sleep(0.35)
        raise CheckFailure("滚动整页后仍找不到小题%d 的状态节点" % q_index)

    def read_question(self, q_index):
        return self.locate_question(q_index)[0]

    def question_count_on_page(self, n_questions):
        states = self.collect_question_states(n_questions)
        self.check(set(states) == set(range(1, n_questions + 1)),
                   "小题 contentDescription 数量/编号不符：期望 1..%d，实际 %r"
                   % (n_questions, sorted(states)))
        return states

    def verify_question_count(self, n_questions):
        self.question_count_on_page(n_questions)
        return self.ui.dump()

    def _answer_button(self, tree, q_index, word, state_node):
        def matches(n):
            return (n.text == word or n.desc == word) and n.width > 0 and n.height > 0

        bounds = state_node.bounds
        candidates = [n for n in tree.nodes if matches(n) and inside(n.center, bounds)]
        if not candidates:
            candidates = [n for n in tree.nodes if matches(n)]
        if not candidates:
            raise CheckFailure("找不到小题%d 的「%s」按钮" % (q_index, word))
        ref = state_node.center

        def dist(n):
            return abs(n.center[0] - ref[0]) + abs(n.center[1] - ref[1])

        return sorted(candidates, key=dist)[0]

    def set_answer(self, page0, q_index, target):
        """Click 是/否 until question q (1-based) has ``target`` (1/0/None)."""
        current, _ = self.locate_question(q_index)
        if current == target:
            self.answers[(page0, q_index - 1)] = target
            return
        if target is not None:
            word = "是" if target == 1 else "否"
        else:  # cancel current selection
            word = "是" if current == 1 else "否"
        def find_button(tree):
            nodes = self.question_state_nodes(tree)
            if q_index not in nodes:
                return None
            try:
                return self._answer_button(tree, q_index, word, nodes[q_index])
            except CheckFailure:
                return None

        for attempt in (1, 2):
            self.tap_visible(find_button,
                             "第 %d 页小题%d 的「%s」按钮"
                             % (page0 + 1, q_index, word))
            try:
                self.wait_question_state(q_index, target, timeout=8)
                break
            except CheckFailure:
                if attempt == 2:
                    raise
                time.sleep(0.4)
        self.answers[(page0, q_index - 1)] = target
        print("    · 第 %d 页小题%d -> %r" % (page0 + 1, q_index, target))

    def wait_question_state(self, q_index, target, timeout=8):
        deadline = time.time() + timeout
        while time.time() < deadline:
            states = self.question_states(self.ui.dump())
            if q_index in states and states[q_index] == target:
                return
            if q_index not in states:  # 被滚出视口：向下找
                self.ui.scroll_vertical(down=True, ratio=0.5)
            time.sleep(0.3)
        raise CheckFailure("小题%d 等待答案变为 %r 超时（当前界面 dump 已存工件）"
                           % (q_index, target))

    def verify_page(self, page0, content_rows, n_questions):
        """Verify the whole page: 3 cards original text + question count."""
        tree = self.scroll_to_top()
        got = self.cards(tree)
        row = content_rows[page0]
        want = {"card_seq": row[0], "card_title": row[1], "card_body": row[2]}
        for key in want:
            self.check(got[key] is not None,
                       "第 %d 页缺少控件 %s" % (page0 + 1, key))
            if got[key] != want[key]:
                self.save_text(self._cur_rec, "mismatch_page%d_%s_expected.txt"
                               % (page0 + 1, key), want[key])
                self.save_text(self._cur_rec, "mismatch_page%d_%s_actual.txt"
                               % (page0 + 1, key), got[key])
                raise CheckFailure(
                    "第 %d 页 %s 原文不符（期望 %s，实际 %s）"
                    % (page0 + 1, key, short(want[key], 120),
                       short(got[key], 120)))
        # A->B->C order from top to bottom
        ys = [tree.find_one(rid_contains=k).bounds[1]
              for k in ("card_seq", "card_title", "card_body")]
        self.check(ys[0] <= ys[1] <= ys[2],
                   "第 %d 页三张卡片顺序不符（y=%r）" % (page0 + 1, ys))
        # 小题可能在视口下方：滚动采集并集后计数
        states = self.collect_question_states(n_questions)
        self.check(set(states) == set(range(1, n_questions + 1)),
                   "第 %d 页小题数/编号不符：期望 1..%d，实际 %r"
                   % (page0 + 1, n_questions, sorted(states)))
        ind = self.page_indicator(tree)
        self.check(ind == (page0 + 1, len(content_rows)),
                   "第 %d 页题号指示器 %r 不符" % (page0 + 1, ind))
        return tree

    def nav(self, which: str):
        rid = {"prev": "btn_prev", "next": "btn_next",
               "jump": "btn_jump", "export": "btn_export"}[which]
        self.ui.wait_for(lambda t: t.find_one(rid_contains=rid), 15, rid)
        return self.tap_visible(lambda t: t.find_one(rid_contains=rid), rid)

    def button_enabled(self, rid_part) -> bool:
        node = self.ui.wait_for(lambda t: t.find_one(rid_contains=rid_part),
                                15, rid_part)
        return node.enabled

    # -- grid page --------------------------------------------------
    def open_grid(self):
        self.nav("jump")
        self.ui.wait_text("题号选择", timeout=15)

    def grid_cells(self, tree=None):
        tree = tree or self.ui.dump()
        cells = {}
        for node in tree.nodes:
            m = GRID_CELL_RE.search(node.desc)
            if m:
                cells[int(m.group(1))] = m.group(2)
        return cells

    def _grid_cell_node(self, tree, page1):
        pat = re.compile(r"第\s*%d\s*题\s*(已答完|答了未答完|未答)" % page1)
        for node in tree.nodes:
            if pat.search(node.desc):
                return node
        return None

    def grid_goto(self, page1, timeout=30):
        self.open_grid()
        return self.grid_jump_to(page1, timeout)

    def grid_jump_to(self, page1, timeout=30):
        """Tap cell ``page1`` in the grid that is currently displayed."""
        finder = lambda t: self._grid_cell_node(t, page1)  # noqa: E731
        try:
            self.tap_visible(finder, "题号页第 %d 题格子" % page1,
                             max_attempts=12)
        except CheckFailure:
            raise CheckFailure("题号选择页找不到第 %d 题格子" % page1)
        ind = self.wait_page1(page1)
        self.check(ind[0] == page1,
                   "从题号页点第 %d 题后主界面显示 %r" % (page1, ind))
        return ind

    def grid_statuses(self, expected_pages):
        tree = self.ui.dump()
        cells = self.grid_cells(tree)
        for page in expected_pages:
            self.check(page in cells, "题号页缺少第 %d 题格子" % page)
        return cells, tree

    def grid_colour_check(self, screenshot, tree, page1, expected_status):
        node = self._grid_cell_node(tree, page1)
        self.check(node is not None, "题号页缺少第 %d 题格子" % page1)
        x1, y1, x2, y2 = shrink_bounds(node.bounds, 0.25)
        res = wb.check_image(screenshot,
                             crop=(x1, y1, x2 - x1, y2 - y1))
        px = res["pixels"]
        avg = (res["sum"]["r"] / px, res["sum"]["g"] / px, res["sum"]["b"] / px)
        best, distances, margin = classify_status_colour(avg)
        detail = ("第%d题 期望=%s 判定=%s avg=(%.1f,%.1f,%.1f) margin=%.1f"
                  % (page1, STATUS_CN[expected_status], STATUS_CN[best],
                     avg[0], avg[1], avg[2], margin))
        self.check(best == expected_status,
                   "题号格颜色不符：%s；距离=%r"
                   % (detail, {STATUS_CN[k]: round(v, 1)
                               for k, v in distances.items()}))
        return {"page": page1, "expected": EXPECTED_STATUS_NAME(expected_status),
                "measured": EXPECTED_STATUS_NAME(best), "avg_rgb": list(avg),
                "distance": {k: round(v, 1) for k, v in distances.items()},
                "margin": round(margin, 1), "detail": detail}

    # ==================================================================
    # import / export through the real SAF pickers
    # ==================================================================
    def push_file(self, local: str, name: str) -> str:
        self.ui.shell("mkdir", "-p", REMOTE_DL, acceptable=(0, 1))
        remote = REMOTE_DL + "/" + name
        self.ui.rm_remote(remote)
        self.ui.push(local, remote)
        time.sleep(0.4)
        return remote

    def push_bytes(self, name: str, data: bytes) -> str:
        tmp = os.path.join(tempfile.mkdtemp(prefix="e2e-push-"), name)
        with open(tmp, "wb") as fh:
            fh.write(data)
        return self.push_file(tmp, name)

    def assert_no_permission_dialog(self):
        focus = self.ui.current_focus()
        self.check("permissioncontroller" not in focus
                   and "GrantPermissions" not in focus,
                   "出现权限弹窗（SPEC 要求 SAF 全程无权限申请）: %r" % focus)

    def _switch_picker_list_view(self, tree=None):
        """DocumentsUI 网格视图最后一行可能不可点：切到 List view 后再选。"""
        tree = tree or self.ui.dump()
        node = (tree.find_one(desc_contains="List view")
                or tree.find_one(text="List view")
                or tree.find_one(desc_contains="列表视图")
                or tree.find_one(text="列表视图"))
        if node is None:
            return False
        self.ui.tap_node(node)
        time.sleep(0.9)
        return True

    def saf_pick_file(self, filename: str, timeout: float = 60.0):
        """In ACTION_OPEN_DOCUMENT picker: go to Downloads, tap the file.

        兜底：网格视图最后一行按钮可能不可点（Lead 冒烟实测）——找不到/点击未生效时
        切换到 List view 再滚动查找；点击前用 tap_visible 确保文件项完整可见。
        """
        self.ui.wait_activity("documentsui", timeout=20)
        time.sleep(0.8)
        deadline = time.time() + timeout
        navigated = False
        switched_list = False
        scrolled = 0
        click_attempts = 0
        last_nodes = []
        while time.time() < deadline:
            tree = self.ui.dump()
            node = self._find_file_node(tree, filename)
            if node is not None:
                click_attempts += 1
                self.tap_visible(
                    lambda t: self._find_file_node(t, filename),
                    "SAF 文件项 %s" % filename)
                time.sleep(0.9)
                try:
                    self._wait_picker_closed(timeout=8)
                    return
                except CheckFailure:
                    confirm = self.find_text_any(self.ui.dump(),
                                                 ["Open", "打开", "确定"])
                    if confirm is not None:
                        self.ui.tap_node(confirm)
                        try:
                            self._wait_picker_closed()
                            return
                        except CheckFailure:
                            pass
                    if not switched_list and self._switch_picker_list_view():
                        switched_list = True
                        scrolled = 0
                        time.sleep(0.8)
                        continue
                    if click_attempts >= 3:
                        raise CheckFailure(
                            "SAF 文件项 %r 点击 %d 次后选择器仍未关闭"
                            % (filename, click_attempts))
            last_nodes = [n.text for n in tree.nodes if n.text][:20]
            if not navigated:
                if self._try_goto_downloads():
                    navigated = True
                    time.sleep(1.2)
                    continue
            if scrolled >= 3 and not switched_list:
                if self._switch_picker_list_view(tree):
                    switched_list = True
                    scrolled = 0
                    time.sleep(0.8)
                    continue
            self.ui.scroll_vertical(down=True, ratio=0.5)
            scrolled += 1
            time.sleep(0.6)
        raise CheckFailure(
            "SAF 文件选择器找不到 %r（已尝试 Downloads 根目录/List view；"
            "当前可见文本=%r）" % (filename, last_nodes))

    def _find_file_node(self, tree, filename):
        for n in tree.find(text=filename):
            if n.width > 0 and n.height > 0:
                return n
        for n in tree.find(contains=filename):
            if n.width > 0 and n.height > 0:
                return n
        stem = filename.rsplit(".", 1)[0]
        for n in tree.find(contains=stem):
            if n.width > 0 and n.height > 0:
                return n
        return None

    def _try_goto_downloads(self) -> bool:
        """Open the picker's roots drawer and select Downloads. True if tapped."""
        tree = self.ui.dump()
        # 1) Download root may already be visible in a drawer/roots list
        node = self.find_text_any(tree, ["Downloads", "下载"])
        if node is not None and node.width > 0:
            self.ui.tap_node(node)
            return True
        # 2) open the roots drawer via the navigation button
        for hint in ("Show roots", "显示根目录", "根目录", "Open navigation drawer",
                     "导航", "打开抽屉"):
            nodes = tree.find(desc_contains=hint) or tree.find(contains=hint)
            if nodes:
                self.ui.tap_node(nodes[0])
                time.sleep(0.9)
                break
        tree = self.ui.dump()
        node = self.find_text_any(tree, ["Downloads", "下载"])
        if node is not None and node.width > 0:
            self.ui.tap_node(node)
            return True
        return False

    def _find_edit_text(self, tree):
        return (tree.find_one(cls_contains="EditText")
                or tree.find_one(rid_contains="filename"))

    def saf_save_file(self, filename: str, timeout: float = 45.0):
        """In ACTION_CREATE_DOCUMENT picker: go to Downloads, set name, Save."""
        self.ui.wait_activity("documentsui", timeout=20)
        time.sleep(1.0)
        # deterministic location: Downloads
        navigated = self._try_goto_downloads()
        time.sleep(1.0)
        edit = self._find_edit_text(self.ui.dump())
        if edit is None:
            raise CheckFailure("SAF 保存对话框中找不到文件名输入框")
        self.ui.tap_node(edit)
        time.sleep(0.4)
        self.ui.clear_focused_text()
        self.ui.input_text(filename)
        time.sleep(0.3)
        self.ui.dismiss_ime()
        tree = self.ui.dump()
        save = self.find_text_any(tree, ["Save", "SAVE", "保存", "确定"])
        if save is None:
            raise CheckFailure("SAF 保存对话框中找不到「Save/保存」按钮")
        self.ui.tap_node(save)
        time.sleep(1.2)
        # The soft keyboard may still cover the bottom bar; hide it and retry once
        if "documentsui" in self.ui.current_package():
            self.ui.dismiss_ime()
            tree = self.ui.dump()
            save = self.find_text_any(tree, ["Save", "SAVE", "保存"])
            if save is not None:
                self.ui.tap_node(save)
                time.sleep(1.2)
        # "file already exists" confirmation
        tree = self.ui.dump()
        replace = self.find_text_any(tree, ["Replace", "替换", "覆盖"])
        if replace is not None:
            self.ui.tap_node(replace)
            time.sleep(1.0)
        self._wait_picker_closed()
        return navigated

    def _wait_picker_closed(self, timeout: float = 25.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            act = self.ui.current_activity()
            focus = self.ui.current_focus()
            if "documentsui" not in act and "documentsui" not in focus:
                return act
            time.sleep(0.3)
        raise CheckFailure("SAF 文件选择器未关闭（当前 %r）"
                           % self.ui.current_activity())

    # -- app-level import/export ------------------------------------
    def launch_fresh_import(self):
        self.check(self.ui.clear_app_data(PKG), "pm clear 失败（APK 是否已安装？）")
        # pm clear 后答案归零：重置答案跟踪矩阵，避免多 flow 同进程运行时的跨 flow 残留
        self.answers = {}
        self.ui.start_activity(MAIN)
        self.ui.wait_text("导入内容输入表格", timeout=30)
        self.ui.wait_text("开始标注", timeout=10)

    def import_file(self, which: str, filename: str, expect_contains: str):
        button = "导入内容输入表格" if which == "content" else "导入规则输入表格"
        self.ui.wait_text(button, timeout=15)
        self.tap_visible(lambda t: t.find_one(text=button), button)
        self.saf_pick_file(filename)
        self.assert_no_permission_dialog()
        self.ui.wait_for(lambda t: t.find_one(contains=expect_contains),
                         30, "导入成功状态 %r" % expect_contains)
        return self.import_status()

    def import_status(self):
        tree = self.ui.dump()
        content = tree.find_one(rid_contains="tv_content_status")
        rule = tree.find_one(rid_contains="tv_rule_status")
        err = tree.find_one(rid_contains="tv_import_error")
        start = tree.find_one(rid_contains="btn_start")
        return {
            "content": "" if content is None else content.text,
            "rule": "" if rule is None else rule.text,
            "error": "" if err is None else err.text,
            "start_enabled": bool(start is not None and start.enabled),
            "error_visible": bool(err is not None and err.text.strip()),
        }

    def import_expect_error(self, which: str, filename: str,
                            must_contain):
        button = "导入内容输入表格" if which == "content" else "导入规则输入表格"
        self.ui.wait_text(button, timeout=15)
        self.tap_visible(lambda t: t.find_one(text=button), button)
        self.saf_pick_file(filename)
        self.assert_no_permission_dialog()

        def has_expected_error(tree):
            node = tree.find_one(rid_contains="tv_import_error")
            if node is None or not node.text.strip():
                return None
            return node if all(part in node.text for part in must_contain) else None

        self.ui.wait_for(has_expected_error, 30,
                         "导入错误信息（需含 %r）" % (must_contain,))
        status = self.import_status()
        for part in must_contain:
            self.check(part in status["error"],
                       "错误信息 %r 未包含 %r" % (status["error"], part))
        self.check(not status["start_enabled"],
                   "导入失败后「开始标注」应保持禁用")
        return status

    def tap_start(self):
        node = self.ui.wait_for(lambda t: t.find_one(rid_contains="btn_start"),
                                15, "开始标注按钮")
        self.check(node.enabled, "「开始标注」按钮未启用")
        self.tap_visible(lambda t: t.find_one(rid_contains="btn_start"),
                         "开始标注按钮")
        self.wait_page_ready(30)
        self.wait_page1(1)
        self.assert_no_permission_dialog()
        return self.page_indicator()

    def wait_export_dialog(self, timeout=45.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            tree = self.ui.dump()
            for node in tree.nodes:
                if "导出成功" in node.text or "导出成功" in node.desc:
                    return "success", node.text or node.desc
                if "导出失败" in node.text or "导出失败" in node.desc:
                    return "failure", node.text or node.desc
            time.sleep(0.5)
        raise CheckFailure("点击导出后 45s 内未出现导出结果对话框")

    def dismiss_dialog(self):
        tree = self.ui.dump()
        node = self.find_text_any(tree, ["确定", "OK", "好", "知道了", "关闭"])
        if node is not None and node.width > 0:
            self.ui.tap_node(node)
        else:
            self.ui.back()
        time.sleep(0.8)

    # ==================================================================
    # v1.1-R16 本地翻译弹窗
    # ==================================================================
    def open_translate_dialog(self, timeout=120):
        """Tap 翻译 and return (title_text, result_text, tree) once the dialog is up."""
        self.tap_visible(
            lambda t: (t.find_one(rid_contains="btn_translate")
                       or t.find_one(text="翻译")),
            "翻译按钮")
        # 注意：wait_for 返回的是命中的 Node（不是整棵树），弹窗定位需要重新 dump
        self.ui.wait_for(
            lambda t: (t.find_one(contains="本地翻译")
                       or t.find_one(contains="翻译失败")),
            timeout, "翻译弹窗")
        tree = self.ui.dump()
        failed = tree.find_one(contains="翻译失败")
        if failed is not None:
            raise CheckFailure("翻译失败弹窗：%r" % short(failed.text, 300))
        title = (tree.find_one(rid_contains="tv_translate_title")
                 or tree.find_one(contains="本地翻译"))
        result = tree.find_one(rid_contains="tv_translate_result")
        self.check(title is not None, "翻译弹窗缺少标题控件 tv_translate_title")
        self.check(result is not None, "翻译弹窗缺少译文控件 tv_translate_result")
        return title.text, result.text, tree

    def verify_translate_dialog_structure(self, tree):
        """Dialog 必须可滚动（sv_translate ScrollView），返回结构数据。"""
        sv = tree.find_one(rid_contains="sv_translate")
        scrollables = tree.find(scrollable=True)
        self.check(sv is not None or scrollables,
                   "翻译弹窗缺少可滚动容器（sv_translate）")
        return {"sv_translate": sv is not None,
                "scrollable_nodes": len(scrollables)}

    def scroll_translate_dialog(self, tree):
        """在译文区域内滑动，验证弹窗不崩溃（可滚动证据）。"""
        result = tree.find_one(rid_contains="tv_translate_result")
        self.check(result is not None, "翻译弹窗缺少译文控件")
        x1, y1, x2, y2 = result.bounds
        cx = (x1 + x2) // 2
        if y2 - y1 < 80:
            raise CheckFailure("译文控件高度不足，无法滚动验证: %r" % (result.bounds,))
        self.ui.swipe(cx, y2 - 40, cx, y1 + 40, duration_ms=400)
        time.sleep(0.4)
        after = self.ui.dump()
        self.check(after.find_one(contains="本地翻译") is not None,
                   "滚动译文后翻译弹窗消失/崩溃")

    def tap_copy_translation(self):
        """点「复制译文」；返回是否观察到 Toast「译文已复制」（剪贴板校验可选）。"""
        tree = self.ui.dump()
        node = self.find_text_any(tree, ["复制译文"])
        self.check(node is not None, "翻译弹窗缺少「复制译文」按钮")
        self.ui.tap_node(node)
        toast = False
        deadline = time.time() + 4
        while time.time() < deadline:
            try:
                t = self.ui.dump()
            except uilib.UiError:
                break
            if t.find_one(contains="译文已复制") is not None:
                toast = True
                break
            if t.find_one(contains="本地翻译") is None:
                # AlertDialog 按钮点击后自动关闭；继续短暂等待 Toast
                time.sleep(0.2)
        return toast

    def close_translate_dialog(self):
        tree = self.ui.dump()
        if tree.find_one(contains="本地翻译") is None:
            return False
        node = self.find_text_any(tree, ["关闭"])
        self.check(node is not None, "翻译弹窗缺少「关闭」按钮")
        self.ui.tap_node(node)
        self.ui.wait_text_gone("本地翻译", timeout=10)
        return True

    # ==================================================================
    # v1.1-R17 导入已标注数据
    # ==================================================================
    def open_more_menu(self, rec=None, menu_shot=None, timeout=12):
        """打开顶栏「更多」菜单并返回菜单项节点（失败时用 DPAD 兜底触发）。"""
        self.tap_visible(
            lambda t: (t.find_one(rid_contains="btn_more")
                       or t.find_one(text="更多")
                       or t.find_one(contains="⋯")),
            "更多菜单按钮")
        time.sleep(0.8)
        if rec is not None and menu_shot:
            self.shot(rec, menu_shot)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                tree = self.ui.dump()
            except uilib.UiError:
                time.sleep(0.3)
                continue
            node = (tree.find_one(text="导入已标注数据")
                    or tree.find_one(contains="导入已标注数据"))
            if node is not None:
                return node
            time.sleep(0.4)
        # 兜底：PopupMenu 通常只有一项，DPAD_DOWN + ENTER 触发
        self.ui.press("KEYCODE_DPAD_DOWN")
        time.sleep(0.3)
        self.ui.press("KEYCODE_ENTER")
        time.sleep(1.0)
        tree = self.ui.dump()
        if (tree.find_one(contains="覆盖当前全部答案") is not None
                or "documentsui" in self.ui.current_activity()):
            return None
        raise CheckFailure("无法定位「更多」菜单项「导入已标注数据」")

    def start_import_annotated(self, rec=None, menu_shot=None, timeout=15,
                               confirm_shot=None):
        """菜单 → 导入已标注数据；若弹覆盖确认则点「继续」。返回是否出现确认弹窗。"""
        item = self.open_more_menu(rec=rec, menu_shot=menu_shot)
        if item is not None:
            self.ui.tap_node(item)
        time.sleep(1.0)
        tree = self.ui.dump()
        confirmed = False
        if tree.find_one(contains="覆盖当前全部答案") is not None:
            confirmed = True
            if rec is not None and confirm_shot:
                self.shot(rec, confirm_shot)
            btn = self.find_text_any(tree, ["继续", "确定", "覆盖"])
            self.check(btn is not None, "覆盖确认弹窗缺少「继续」按钮")
            self.ui.tap_node(btn)
            time.sleep(0.8)
        return confirmed

    def wait_import_annotated_result(self, timeout=120):
        """等待「导入成功」或「导入已标注数据失败」弹窗，返回 (ok, message, tree)。"""
        def finder(tree):
            for node in tree.nodes:
                if ("导入已标注数据失败" in node.text
                        or "导入成功" in node.text):
                    return node
            return None
        self.ui.wait_for(finder, timeout, "导入已标注数据结果弹窗")
        tree = self.ui.dump()
        fail = tree.find_one(contains="导入已标注数据失败")
        success = (fail is None) and (tree.find_one(contains="导入成功") is not None)
        texts = [n.text for n in tree.nodes if n.text]
        out = ""
        if success:
            for tx in texts:
                if "已导入" in tx and "行答案" in tx:
                    out = tx
                    break
        else:
            cands = [tx for tx in texts
                     if tx not in ("导入已标注数据失败", "确定", "取消",
                                   "继续", "关闭")]
            # 弹窗可能叠在主页之上（多窗口 dump）：优先取“像错误原因”的文本
            keyed = [tx for tx in cands
                     if ("已标注数据" in tx or "行" in tx or "列" in tx
                         or "答案" in tx or "序号" in tx)]
            if keyed:
                out = max(keyed, key=len)
            elif cands:
                out = max(cands, key=len)
            elif fail is not None:
                out = fail.text
        return success, out, tree

    def import_annotated_file(self, filename, rec=None, menu_shot=None,
                              timeout=120, confirm_shot=None):
        confirmed = self.start_import_annotated(
            rec=rec, menu_shot=menu_shot, confirm_shot=confirm_shot)
        self.saf_pick_file(filename)
        self.assert_no_permission_dialog()
        ok, message, tree = self.wait_import_annotated_result(timeout=timeout)
        return ok, message, confirmed, tree

    @staticmethod
    def count_none(answers_rows) -> int:
        return sum(1 for row in answers_rows for v in row if v is None)

    def set_tracker(self, answers_rows):
        self.answers = {}
        for i, row in enumerate(answers_rows):
            for j, value in enumerate(row):
                self.answers[(i, j)] = value

    def expected_states(self, answers_rows, page0):
        return {q + 1: answers_rows[page0][q]
                for q in range(len(answers_rows[page0]))}

    def check_answers_unchanged(self, answers_rows, pages=(0, 1)):
        """回到指定页逐个校对答案与给定矩阵一致（错误导入后答案不得变化）。"""
        for page0 in pages:
            self.grid_goto(page0 + 1)
            want = self.expected_states(answers_rows, page0)
            states = self.collect_question_states(len(want))
            self.check(states == want,
                       "第 %d 页答案被改变：期望 %r，实际 %r"
                       % (page0 + 1, want, states))
        self.grid_goto(1)

    # ==================================================================
    # v2.0-R18 离线神经翻译（进度框 / 结果框 / 取消 / 耗时）
    # ==================================================================
    def collect_page_text(self, page0):
        """镜像 MainActivity.collectPageText：非空卡片以 \n\n 连接（原文不 trim）。"""
        row = self.content[page0]
        parts = [p for p in row[:3] if p is not None and p.strip() != ""]
        return "\n\n".join(parts)

    def nmt_cases(self):
        if not getattr(self, "_nmt_cases", None):
            self._nmt_cases = load_nmt_expected_cases()
        return self._nmt_cases

    def snapshot_nmt_fixtures(self, rec):
        """把本次 E2E 使用的 expected fixtures 快照到 artifacts，并记录 sha256。"""
        path = os.path.join(NMT_EXPECTED_DIR, "v2_expected.json")
        if not os.path.isfile(path):
            rec["data"]["expected_fixture"] = {"missing": True, "path": path}
            return None
        with open(path, "rb") as fh:
            data = fh.read()
        dst = os.path.join(ARTIFACTS, "nmt_expected_snapshot.json")
        with open(dst, "wb") as fh:
            fh.write(data)
        rec["data"]["expected_fixture"] = {
            "path": os.path.relpath(dst, APP_ROOT),
            "bytes": len(data),
            "sha256": sha256_bytes(data),
        }
        rec["evidence"].append(os.path.relpath(dst, APP_ROOT))
        return rec["data"]["expected_fixture"]["sha256"]

    def nmt_expected(self, page0, direction):
        text = self.collect_page_text(page0)
        case = find_nmt_expected(self.nmt_cases(), text, direction)
        self.check(case is not None,
                   "tools/nmt-fixtures/expected 缺少该输入的参考译文"
                   "（direction=%r，输入前 120 字：%r…）" % (direction, text[:120]))
        return text, case

    def click_translate(self):
        self.tap_visible(
            lambda t: (t.find_one(rid_contains="btn_translate")
                       or t.find_one(text="翻译")), "翻译按钮")

    def wait_translate_progress(self, timeout=120):
        def finder(tree):
            node = tree.find_one(rid_contains="tv_translate_progress")
            if node is not None:
                return node
            for n in tree.nodes:
                if ("正在加载离线翻译模型" in n.text) or ("正在翻译" in n.text):
                    return n
            return tree.find_one(rid_contains="btn_translate_cancel")
        self.ui.wait_for(finder, timeout, "翻译进度框")
        tree = self.ui.dump()
        prog = tree.find_one(rid_contains="tv_translate_progress")
        return tree, (prog.text if prog is not None else "")

    def wait_translate_result(self, timeout=NMT_TIMEOUT_SECONDS, poll=0.3):
        """轮询直到结果/失败框；同一次 dump 里同时记录进度框与阶段文案。

        注意：翻译进行中 UI 持续更新/进度条动画会让 `uiautomator dump` 等到 idle
        （最长 ~10s）才返回；因此不能“先 dump 检测到进度框、再重新 dump 取文案”，
        必须复用同一次 dump 的树。进度截图应在任何阻塞 dump 之前立即抓取。
        """
        t0 = time.time()
        stages = []
        last_text = None
        progress_seen = False
        progress_first_text = None
        progress_first_t = None
        while time.time() - t0 < timeout:
            tree = self.ui.dump()
            title = tree.find_one(rid_contains="tv_translate_title")
            fail = tree.find_one(contains="翻译失败")
            prog = tree.find_one(rid_contains="tv_translate_progress")
            cancel_btn = tree.find_one(rid_contains="btn_translate_cancel")
            if not progress_seen and (prog is not None or cancel_btn is not None):
                progress_seen = True
                progress_first_t = round(time.time() - t0, 2)
                if prog is not None:
                    progress_first_text = prog.text or ""
                elif cancel_btn is not None:
                    progress_first_text = cancel_btn.text or ""
            if prog is not None:
                txt = prog.text or ""
                if txt != last_text:
                    stages.append({"t": round(time.time() - t0, 2), "text": txt})
                    last_text = txt
            if title is not None:
                title_text = title.text or ""
                if "本地神经翻译" in title_text:
                    kind = "nmt"
                elif "词典直译" in title_text:
                    kind = "dict"
                else:
                    kind = "unknown"
                return {"kind": kind, "tree": tree, "title": title_text,
                        "elapsed_s": round(time.time() - t0, 2),
                        "stages": stages,
                        "progress_seen": progress_seen,
                        "progress_first_text": progress_first_text,
                        "progress_first_t": progress_first_t}
            if fail is not None:
                return {"kind": "failure", "tree": tree,
                        "title": fail.text or "",
                        "elapsed_s": round(time.time() - t0, 2),
                        "stages": stages,
                        "progress_seen": progress_seen,
                        "progress_first_text": progress_first_text,
                        "progress_first_t": progress_first_t}
            time.sleep(poll)
        raise CheckFailure("翻译 %ss 内未出现结果/失败弹窗（进度已观察=%s，最后进度文案=%r）"
                           % (timeout, progress_seen, last_text))

    def parse_translate_result(self, tree):
        out = {}
        for key, rid in (("title", "tv_translate_title"),
                         ("note", "tv_translate_note"),
                         ("result", "tv_translate_result")):
            node = tree.find_one(rid_contains=rid)
            out[key] = node.text if node is not None else ""
        return out

    def close_translate_result(self):
        tree = self.ui.dump()
        if tree.find_one(rid_contains="tv_translate_result") is None:
            return False
        node = self.find_text_any(tree, ["关闭"])
        self.check(node is not None, "翻译结果框缺少「关闭」按钮")
        self.ui.tap_node(node)
        deadline = time.time() + 10
        while time.time() < deadline:
            if self.ui.dump().find_one(rid_contains="tv_translate_result") is None:
                return True
            time.sleep(0.2)
        raise CheckFailure("翻译结果框未关闭")

    def cancel_translation(self):
        tree = self.ui.dump()
        btn = tree.find_one(rid_contains="btn_translate_cancel")
        if btn is None:
            btn = self.find_text_any(tree, ["取消"])
        self.check(btn is not None, "翻译进度框缺少「取消」按钮")
        self.ui.tap_node(btn)

    # ---- 通过 dumpsys window 快速观测对话框（uiautomator dump 在翻译动画期间会 wait-for-idle）----
    def _app_dialog_frames(self):
        """返回 app 的 ty=APPLICATION 对话框窗口 frame 列表（不含 BASE_APPLICATION 主窗口）。"""
        try:
            out = self.ui.dumpsys("window", "windows")
        except uilib.UiError:
            return []
        frames = []
        for block in re.split(r"\n\s*Window #", out)[1:]:
            if "com.mjif.datannotation" not in block:
                continue
            if "ty=APPLICATION" not in block or "ty=BASE_APPLICATION" in block:
                continue
            m = re.search(r"frame=\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", block)
            if m:
                frames.append(tuple(int(v) for v in m.groups()))
        return frames

    def _wait_dialog_frame(self, predicate, timeout=60.0, poll=0.15):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            frames = self._app_dialog_frames()
            for frame in frames:
                last = frame
                if predicate(frame):
                    return frame
            time.sleep(poll)
        return None

    def _progress_dialog_frame(self, timeout=60.0):
        # 进度框：宽度接近全屏、高度较小（校准值 442px；留余量 <=650）
        return self._wait_dialog_frame(
            lambda f: (f[2] - f[0]) >= 600 and (f[3] - f[1]) <= 650,
            timeout=timeout)

    def _result_dialog_frame(self, timeout=300.0):
        # 结果框：高度较大（校准值 ~1335px；留余量 >650）
        return self._wait_dialog_frame(lambda f: (f[3] - f[1]) > 650,
                                       timeout=timeout)

    def _density_scale(self):
        if getattr(self, "_density", None) is None:
            out = self.ui.shell("wm", "density", acceptable=(0, 1))
            m = re.search(r"(\d+)", out)
            self._density = (int(m.group(1)) / 160.0) if m else 2.625
        return self._density

    def _cancel_button_point(self, frame):
        """由进度框窗口 frame 推算「取消」按钮点（按 420dpi 校准：右 74.7dp / 下 48.4dp）。"""
        scale = self._density_scale()
        x1, y1, x2, y2 = frame
        return (int(x2 - 74.7 * scale), int(y2 - 48.4 * scale))

    def nmt_translate_page(self, rec, page0, direction,
                           shot_progress, shot_result,
                           timeout=NMT_TIMEOUT_SECONDS,
                           min_similarity=0.78,
                           min_latin_ratio=None,
                           min_cjk_ratio=None,
                           length_ratio_range=(0.6, 1.6)):
        """执行一次神经翻译：进度框/结果框用 dumpsys window 快速观测 + 截图证据。

        关键时序（Lead 2026-12-01 复核）：
        - uiautomator dump 在翻译期间会 wait-for-idle（进度条动画/持续 UI 更新），常延迟
          到翻译结束才返回 → 不能靠 dump 轮询进度框；
        - 点击「翻译」后立即截图（screencap 无 idle 等待），再用 `dumpsys window windows`
          （无 idle 等待）轮询 app 的 ty=APPLICATION 对话框窗口 frame：
          高度小的 = 进度框（校准 442px），高度大的 = 结果框（校准 ~1335px）；
        - 结果框出现（UI 静止）后再用 uiautomator dump 解析标题/译文。
        验收口径：跨平台 ORT ULP 差异允许措辞级不同 → difflib 相似度+结构断言。
        """
        # 0) 点击前确保没有残留结果框，且页码正确（修复首轮时序错位的可能来源）
        tree = self.ui.dump()
        if tree.find_one(rid_contains="tv_translate_result") is not None:
            self.close_translate_result()
            tree = self.ui.dump()
        ind = self.page_indicator(tree)
        self.check(ind is not None and ind[0] == page0 + 1,
                   "点击翻译前页码不符：期望第 %d 页，实际 %r" % (page0 + 1, ind))
        text, case = self.nmt_expected(page0, direction)
        expected = case.get("output")
        self.check(expected is not None,
                   "fixture case 缺少译文（既无 translated 也无 output）: %r"
                   % (case.get("id") or case.get("source"),))
        base = os.path.splitext(shot_result)[0]
        self.save_text(rec, base + "_input.txt", text)
        self.save_text(rec, base + "_expected.txt", expected)

        # 1) 点击翻译 → 先用 dumpsys 快速确认进度框窗口（无 idle 等待），再截图
        t_click = time.time()
        self.click_translate()
        progress_frame = None
        result_frame = None
        t_progress = None
        deadline = time.time() + 20
        while time.time() < deadline:
            frames = self._app_dialog_frames()
            for frame in frames:
                h = frame[3] - frame[1]
                if h <= 650 and progress_frame is None:
                    progress_frame = frame
                    t_progress = time.time()
                if h > 650:
                    result_frame = frame
            if progress_frame is not None or result_frame is not None:
                break
            time.sleep(0.15)
        # 确认进度框窗口后再截图（screencap 无 idle 等待；截图本身约 1.5–2s，
        # 在翻译完成前启动即可拍到进度框，截图 24/26/30 为证据）
        progress_shot = None
        stage2_shot = None
        t_shot = time.time()
        if progress_frame is not None and result_frame is None:
            # 窗口 frame 出现可能早于首帧绘制（模型加载期间合成器延迟）→ 稍等再截图
            time.sleep(0.6)
            progress_shot = self.shot(rec, shot_progress)
            t_shot = time.time()
            if not any((f[3] - f[1]) > 650 for f in self._app_dialog_frames()):
                stage2_shot = self.shot(
                    rec, os.path.splitext(shot_progress)[0] + "_stage2")
        # 3) 等待结果框窗口（高度大；失败弹窗也是大窗口）
        if result_frame is None:
            result_frame = self._result_dialog_frame(timeout=timeout)
        t_result = time.time()
        self.check(result_frame is not None,
                   "翻译 %ss 内未出现结果/失败对话框窗口" % timeout)

        # 4) UI 已静止 → uiautomator dump 解析结果（必要时重试）
        parsed = None
        tree = None
        for _attempt in range(4):
            tree = self.ui.dump()
            title = tree.find_one(rid_contains="tv_translate_title")
            fail = tree.find_one(contains="翻译失败")
            if title is not None or fail is not None:
                parsed = self.parse_translate_result(tree)
                break
            time.sleep(0.4)
        self.check(parsed is not None, "结果框出现后无法解析标题/译文")
        actual = parsed["result"]
        self.save_text(rec, base + "_actual.txt", actual)

        # 5) 断言：标题/方向/相似度/结构
        fail_node = tree.find_one(contains="翻译失败")
        self.check(fail_node is None,
                   "翻译失败弹窗：%r"
                   % short(fail_node.text if fail_node is not None else "", 300))
        self.check("本地神经翻译" in parsed["title"],
                   "结果框标题缺少「本地神经翻译」: %r" % parsed["title"])
        expected_dir_label = "中 → 英" if direction == "zh_en" else "英 → 中"
        self.check(expected_dir_label in parsed["title"],
                   "方向标签不符（期望含 %r）: %r"
                   % (expected_dir_label, parsed["title"]))
        similarity = text_similarity(expected, actual)
        exact_match = (actual == expected)
        length_ratio = (len(actual) / len(expected)) if expected else 0.0
        latin_ratio = char_class_ratio(actual, LATIN_RE)
        cjk_ratio = char_class_ratio(actual, CJK_RE)
        self.check(bool(actual.strip()), "译文为空")
        self.check(similarity >= min_similarity,
                   "译文与参考相似度 %.4f < %.2f（expected %d 字 / actual %d 字）"
                   % (similarity, min_similarity, len(expected), len(actual)))
        self.check(length_ratio_range[0] <= length_ratio <= length_ratio_range[1],
                   "译文长度比 %.3f 不在 [%.2f, %.2f]（expected %d / actual %d）"
                   % (length_ratio, length_ratio_range[0], length_ratio_range[1],
                      len(expected), len(actual)))
        if min_latin_ratio is not None:
            self.check(latin_ratio > min_latin_ratio,
                       "拉丁字母占比 %.3f 未超过 %.2f: %r"
                       % (latin_ratio, min_latin_ratio, short(actual, 120)))
        if min_cjk_ratio is not None:
            self.check(cjk_ratio > min_cjk_ratio,
                       "CJK 占比 %.3f 未超过 %.2f: %r"
                       % (cjk_ratio, min_cjk_ratio, short(actual, 120)))
        t_parsed = time.time()
        result_shot = self.shot(rec, shot_result)
        self.close_translate_result()

        timings = {
            "click_to_progress_s": (round(t_progress - t_click, 2)
                                    if t_progress is not None else None),
            "click_to_result_s": round(t_result - t_click, 2),
            "click_to_parsed_s": round(t_parsed - t_click, 2),
            "click_to_close_s": round(time.time() - t_click, 2),
            "progress_screenshot_delay_s": round(t_shot - t_click, 2),
        }
        data = {
            "input_len": len(text),
            "expected_len": len(expected),
            "actual_len": len(actual),
            "similarity": round(similarity, 4),
            "exact_match": exact_match,
            "length_ratio": round(length_ratio, 4),
            "latin_ratio": round(latin_ratio, 4),
            "cjk_ratio": round(cjk_ratio, 4),
            "min_similarity": min_similarity,
            "expected_sha256": sha256_bytes(expected.encode("utf-8")),
            "actual_sha256": sha256_bytes(actual.encode("utf-8")),
            "title": parsed["title"],
            "note": parsed["note"],
            "progress_visible": progress_frame is not None,
            "progress_frame": list(progress_frame) if progress_frame else None,
            "result_frame": list(result_frame) if result_frame else None,
            "progress_text_automated": False,
            "progress_screenshots": [os.path.relpath(pth, APP_ROOT)
                                     for pth in (progress_shot, stage2_shot) if pth],
            "timings": timings,
            "fixture_id": case.get("id"),
            "fixture_source": case.get("source"),
            "fixture_translate_seconds": case.get("translate_seconds"),
        }
        return data, progress_shot, stage2_shot

    def expected_export(self):
        n_rows = len(self.content)
        answers = [[self.answers.get((i, j)) for j in range(len(self.questions))]
                   for i in range(n_rows)]
        return ge.build_export(self.content, self.questions, answers), answers

    def resolve_exported_remote(self, filename: str):
        """Find the file just written by SAF in Downloads (name may be adjusted)."""
        remote = REMOTE_DL + "/" + filename
        if self.ui.remote_exists(remote):
            return remote
        stem = filename.rsplit(".", 1)[0]
        out = self.ui.shell("ls", "-t", REMOTE_DL, acceptable=(0, 1))
        for name in out.splitlines():
            name = name.strip()
            if name and name.startswith(stem):
                candidate = REMOTE_DL + "/" + name
                if self.ui.remote_exists(candidate):
                    return candidate
        return remote

    def export_and_compare(self, rec, filename: str, expected: bytes,
                           expected_name: str, actual_name: str):
        remote = REMOTE_DL + "/" + filename
        self.ui.rm_remote(remote)
        self.tap_visible(lambda t: t.find_one(rid_contains="btn_export"),
                         "导出按钮")
        self.saf_save_file(filename)
        kind, message = self.wait_export_dialog()
        dialog_png = os.path.join(ARTIFACTS, expected_name.replace(
            "_expected.csv", "_dialog.png"))
        self.ui.screenshot(dialog_png)
        rec["evidence"].append(os.path.relpath(dialog_png, APP_ROOT))
        self.check(kind == "success",
                   "APP 显示导出失败：%r" % short(message, 300))
        rec["data"]["export_dialog_message"] = message
        self.dismiss_dialog()
        time.sleep(0.8)
        # pull and compare
        resolved = self.resolve_exported_remote(filename)
        rec["data"]["remote_path"] = resolved
        self.check(self.ui.remote_exists(resolved),
                   "APP 报告导出成功但 %s 不存在（回读校验缺失）" % remote)
        actual_path = os.path.join(ARTIFACTS, actual_name)
        self.ui.pull(resolved, actual_path)
        expected_path = os.path.join(ARTIFACTS, expected_name)
        with open(expected_path, "wb") as fh:
            fh.write(expected)
        with open(actual_path, "rb") as fh:
            actual = fh.read()
        rec["data"]["expected"] = {
            "path": os.path.relpath(expected_path, APP_ROOT),
            "bytes": len(expected), "sha256": sha256_bytes(expected)}
        rec["data"]["actual"] = {
            "path": os.path.relpath(actual_path, APP_ROOT),
            "bytes": len(actual), "sha256": sha256_bytes(actual)}
        diff = ge.describe_diff(expected, actual)
        if diff:
            diff_path = self.save_text(rec, expected_name.replace(
                ".csv", "_diff.txt"), diff + "\n")
            rec["data"]["diff_path"] = os.path.relpath(diff_path, APP_ROOT)
            raise CheckFailure("导出文件与 Python oracle 不逐字节相等：%s"
                               % diff.replace("\n", " | ")[:500])
        # structural checks: rows / columns / CRLF / no BOM / no header
        n_rows = len(self.content)
        n_cols = 1 + len(self.questions)
        lines = actual.split(b"\r\n")
        self.check(actual.endswith(b"\r\n"), "导出文件最后一行缺少 CRLF")
        self.check(not actual.startswith(b"\xef\xbb\xbf"), "导出文件含 UTF-8 BOM")
        self.check(len(lines) == n_rows + 1,
                   "导出文件行数 %d != 期望 %d（尾 CRLF 拆分）"
                   % (len(lines), n_rows + 1))
        # 用独立的 Python csv 再解析一次导出结果：行数/列数/seq 原样
        parsed = ge.parse_all(actual.decode("utf-8"))
        self.check(len(parsed) == n_rows,
                   "导出记录数 %d != 内容表行数 %d" % (len(parsed), n_rows))
        for i, fields in enumerate(parsed):
            self.check(len(fields) == n_cols,
                       "导出第 %d 行字段数 %d != %d"
                       % (i + 1, len(fields), n_cols))
            self.check(fields[0] == self.content[i][0],
                       "导出第 %d 行 A 列 %r != 内容表 seq %r"
                       % (i + 1, fields[0], self.content[i][0]))
        rec["detail"] = ("逐字节相等：%d 字节 sha256=%s；%d 行 × %d 列；"
                         "CRLF 结尾、无 BOM、无表头"
                         % (len(actual), sha256_bytes(actual)[:16],
                            n_rows, n_cols))
        rec["data"]["rows"] = n_rows
        rec["data"]["columns"] = n_cols
        return actual

    # ==================================================================
    # flows
    # ==================================================================
    def run(self, flows):
        try:
            for name in flows:
                fn = getattr(self, "flow_" + name)
                fn()
        finally:
            report = self.build_report()
            path = self.json_path
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            self.write_markdown(report,
                                os.path.join(ARTIFACTS, "e2e_summary.md"))
            print("\n结果 JSON: %s" % os.path.relpath(path, APP_ROOT))
        return report

    # -- flow: apk ---------------------------------------------------
    def flow_apk(self):
        with self.flow("apk", "APK 交付检查（v2.0：ABI/ORT 原生库、NMT 资产、"
                              "badging/签名/零权限、体积 250–270MB）"):
            self.step("apk_verify",
                      "verify_apk.py --expect-nmt：ABI 仅 arm64-v8a+x86_64、"
                      "NMT 资产未压缩、versionCode=3/2.0、体积、签名、零权限",
                      self._step_apk_verify)

    def _step_apk_verify(self, rec):
        json_path = os.path.join(ARTIFACTS, "verify_apk.json")
        cmd = [sys.executable, os.path.join(HERE, "verify_apk.py"),
               "--device", "--expect-nmt",
               "--expect-version-code", "3",
               "--expect-version-name", "2.0",
               "--expect-size-mb", "250,270",
               "--json", json_path]
        if self.apk:
            cmd += ["--apk", self.apk]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        with open(os.path.join(ARTIFACTS, "verify_apk_stdout.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write(proc.stdout + "\n" + proc.stderr)
        rec["evidence"] += ["docs/artifacts/verify_apk_stdout.txt",
                            "docs/artifacts/verify_apk.json"]
        self.check(os.path.isfile(json_path), "verify_apk.py 未生成 JSON 报告")
        with open(json_path, encoding="utf-8") as fh:
            doc = json.load(fh)
        checks = doc.get("checks", [])
        by_name = {c["name"]: c for c in checks}
        rec["data"]["checks"] = checks
        rec["data"]["apk"] = doc.get("apk")
        rec["data"]["mode"] = doc.get("mode")
        rec["data"]["apk_size"] = doc.get("size")
        apk_file = doc.get("apk") or self.apk
        self.check(apk_file and os.path.isfile(apk_file),
                   "verify_apk 报告缺少可读 APK 路径")
        actual_sha = sha256_file(apk_file)
        rec["data"]["apk_sha256"] = actual_sha
        if self.apk_sha256:
            self.check(actual_sha == self.apk_sha256,
                       "APK sha256 不符：期望 %s，实际 %s"
                       % (self.apk_sha256, actual_sha))
        failed = [c for c in checks if c["status"] == "FAIL"]
        detail = "；".join("%s=%s" % (c["name"], c["status"]) for c in checks)
        rec["detail"] = detail
        self.check(doc.get("mode") == "nmt", "verify_apk 未以 --expect-nmt 模式运行")
        self.check(doc.get("pass") and not failed,
                   "APK 检查存在 FAIL：%s"
                   % "；".join("%s: %s" % (c["name"], c["detail"]) for c in failed))
        abi = by_name.get("APK 原生库(ABI)")
        self.check(abi is not None and abi["status"] == "PASS",
                   "缺少 v2.0 ABI/原生库检查结果")
        self.check(abi["data"].get("abis") == ["arm64-v8a", "x86_64"],
                   "ABI 集合应为 ['arm64-v8a','x86_64']，实际 %r"
                   % abi["data"].get("abis"))
        badging = by_name.get("aapt2 badging")
        self.check(badging is not None, "缺少 badging 结果")
        bd = badging.get("data", {})
        self.check(bd.get("versionCode") == "3" and bd.get("versionName") == "2.0",
                   "v2.0 APK 版本应为 versionCode=3 / versionName=2.0，实际 %r/%r"
                   % (bd.get("versionCode"), bd.get("versionName")))
        native = bd.get("native-code") or ""
        self.check("arm64-v8a" in native and "x86_64" in native,
                   "badging native-code 未包含两个 ABI: %r" % native)
        size_check = by_name.get("APK 体积")
        self.check(size_check is not None and size_check["status"] == "PASS",
                   "APK 体积检查未通过: %r"
                   % (None if size_check is None else size_check.get("detail")))
        nmt_assets = by_name.get("NMT 模型资产")
        self.check(nmt_assets is not None and nmt_assets["status"] == "PASS",
                   "NMT 模型资产检查未通过: %r"
                   % (None if nmt_assets is None else nmt_assets.get("detail")))
        rec["data"]["abi"] = abi["data"]
        rec["data"]["nmt_assets"] = nmt_assets["data"]
        rec["data"]["size_check"] = size_check["data"]
        rec["detail"] = (detail + "；ABI=%r；APK %.2f MiB"
                         % (abi["data"].get("abis"),
                            size_check["data"].get("mib", 0)))

    # -- flow: primary ----------------------------------------------
    def flow_primary(self):
        title = ("首启导入→第1页卡片→答题/翻页/跳题状态色→长文页→force-stop 恢复"
                 "→导出逐字节→导出取消/旋转/边界→白平衡")
        with self.flow("primary", title):
            self.step("device", "设备/安装检查", self._step_device, critical=True)
            self.step("first_launch", "首启进入导入页、开始按钮禁用",
                      self._step_first_launch, critical=True)
            self.step("import_content", "SAF 导入内容表样例（28 行）",
                      self._step_import_sample_content, critical=True)
            self.step("import_rule", "SAF 导入规则表样例（3 小题/4 列）",
                      self._step_import_sample_rule, critical=True)
            self.step("start_annotation", "开始标注进入第 1 页",
                      self._step_start_annotation, critical=True)
            self.step("page1_cards", "第 1 页三张卡片完整原文 + 3 小题",
                      self._step_page1_cards, critical=True)
            self.step("answer_interaction", "答题交互：是/否/再点取消",
                      self._step_answer_interaction, critical=True)
            self.step("nav_pages", "上一题/下一题与第 1 页边界",
                      self._step_nav_pages)
            self.step("grid_status", "题号页三种状态 + 内容描述 + 颜色取样",
                      self._step_grid_status)
            self.step("long_page", "第 27 页长文（374 字/8 换行）完整与滚动",
                      self._step_long_page, critical=True)
            self.step("autosave_restore", "force-stop 后恢复到第 27 页且答案在",
                      self._step_autosave_restore)
            self.step("export_byte_exact", "导出 CSV 并 adb pull 逐字节比对",
                      self._step_export_byte_exact, critical=True)
            self.step("export_cancel", "导出取消不报错、不产生文件",
                      self._step_export_cancel)
            self.step("rotation", "旋转锁定竖屏", self._step_rotation)
            self.step("boundaries", "首/末页按钮禁用边界",
                      self._step_boundaries)
            self.step("white_balance", "白平衡截图 ΣR:ΣG:ΣB 偏差 ≤3%",
                      self._step_white_balance)

    def _step_device(self, rec):
        self.ui.wait_for_device(timeout=180)
        self.ui.ensure_unlocked()
        info = self.ui.device_info()
        rec["data"]["device"] = info
        if info.get("sdk") and info["sdk"] < 34:
            raise CheckFailure("模拟器 SDK=%r 过低（期望 API 34–36）"
                               % info["sdk"])
        self.check(self.ui.is_installed(PKG),
                   "APK 未安装：%s（Lead 应先 adb install）" % PKG)
        out = self.ui.shell("dumpsys", "package", PKG, acceptable=(0, 1))
        version = re.search(r"versionName=(\S+)", out)
        rec["detail"] = "设备=%s SDK=%s 屏幕=%s APK=%s" % (
            info.get("model"), info.get("sdk"), info.get("size"),
            version.group(1) if version else "?")

    def _step_first_launch(self, rec):
        self.launch_fresh_import()
        status = self.import_status()
        self.check(not status["start_enabled"],
                   "首启无数据时「开始标注」应为禁用")
        self.check(not status["error_visible"],
                   "首启导入页不应显示错误: %r" % status["error"])
        shot = self.shot(rec, "01_import_page")
        self.save_ui(rec, "01_import_page")
        self.wb_check(rec, shot, "import_page")
        rec["detail"] = "首启进入导入页；开始标注禁用；无错误提示"

    def _step_import_sample_content(self, rec):
        self.push_file(CONTENT_SAMPLE, "content_input_sample.csv")
        status = self.import_file("content", "content_input_sample.csv",
                                  "已导入 28 行")
        self.check("已导入 28 行" in status["content"],
                   "内容表状态未显示已导入 28 行: %r" % status["content"])
        self.check(not status["start_enabled"],
                   "只导入内容表时「开始标注」应仍禁用")
        rec["detail"] = "内容表：%s" % status["content"]

    def _step_import_sample_rule(self, rec):
        self.push_file(RULE_SAMPLE, "rule_input_sample.csv")
        status = self.import_file("rule", "rule_input_sample.csv",
                                  "已导入 3 个小题")
        self.check("已导入 3 个小题" in status["rule"]
                   and "4 列" in status["rule"],
                   "规则表状态未显示 3 小题/4 列: %r" % status["rule"])
        self.check(status["start_enabled"],
                   "两份表格都导入后「开始标注」应启用")
        rec["detail"] = "内容：%s；规则：%s；开始标注已启用" % (
            status["content"], status["rule"])

    def _step_start_annotation(self, rec):
        ind = self.tap_start()
        self.check(ind == (1, 28), "进入主界面题号 %r != (1, 28)" % (ind,))
        shot = self.shot(rec, "02_main_page1")
        self.save_ui(rec, "02_main_page1")
        self.wb_check(rec, shot, "main_page1")
        rec["detail"] = "进入第 1 页；%r" % (ind,)

    def _step_page1_cards(self, rec):
        self.verify_page(0, self.content, len(self.questions))
        rec["detail"] = ("第 1 页三张卡片与内容表第 1 行逐字一致（含说明长文）；"
                         "3 个小题、初始均未答")

    def _step_answer_interaction(self, rec):
        page = 0
        # 是 -> 取消 -> 否 -> 取消 -> 是（覆盖 SPEC §6.3 全部交互）
        self.set_answer(page, 1, 1)
        self.check(self.read_question(1) == 1, "选「是」未生效")
        self.set_answer(page, 1, None)  # 再点已选项 = 取消
        self.check(self.read_question(1) is None,
                   "再次点击已选项未取消为未答")
        self.set_answer(page, 1, 0)
        self.check(self.read_question(1) == 0, "选「否」未生效")
        self.set_answer(page, 1, None)
        self.set_answer(page, 1, 1)
        self.check(self.read_question(1) == 1, "重新选「是」未生效")
        # 答完本页
        self.set_answer(page, 2, 0)
        self.set_answer(page, 3, 1)
        states = self.collect_question_states(3)
        self.check(states == {1: 1, 2: 0, 3: 1},
                   "第 1 页最终答案 %r != {1:1, 2:0, 3:1}" % (states,))
        shot = self.shot(rec, "03_main_page1_answered")
        self.save_ui(rec, "03_main_page1_answered")
        rec["data"]["answers_page1"] = states
        rec["detail"] = "是/否/再点取消均正确；第 1 页最终 {1:是,2:否,3:是}"

    def _step_nav_pages(self, rec):
        self.check(not self.button_enabled("btn_prev"),
                   "第 1 页「上一题」应禁用")
        self.nav("prev")
        time.sleep(0.6)
        self.check(self.page_indicator() == (1, 28),
                   "第 1 页点击禁用的上一题后页码变化")
        self.check(self.button_enabled("btn_next"),
                   "第 1 页「下一题」应启用")
        self.nav("next")
        ind = self.wait_page1(2)
        self.check(ind[0] == 2, "下一题后题号 %r != (2, 28)" % (ind,))
        self.verify_page(1, self.content, len(self.questions))
        self.nav("prev")
        self.wait_page1(1)
        self.check(self.page_indicator() == (1, 28), "上一题未返回第 1 页")
        rec["detail"] = "上/下一题、首屏禁用均正确；第 2 页卡片原文一致"

    def _step_grid_status(self, rec):
        # 初始：第 1 页已答完(蓝)、第 2 页未答(红)
        self.open_grid()
        cells, tree = self.grid_statuses([1, 2])
        self.check(cells.get(1) == "已答完",
                   "第 1 题状态 %r != 已答完" % cells.get(1))
        self.check(cells.get(2) == "未答", "第 2 题状态 %r != 未答" % cells.get(2))
        shot1 = self.shot(rec, "04_grid_initial")
        self.save_ui(rec, "04_grid_initial")
        colours = []
        colours.append(self.grid_colour_check(shot1, tree, 1, "COMPLETE"))
        colours.append(self.grid_colour_check(shot1, tree, 2, "NONE"))
        # 让第 3 页变成"答了未答完"
        self.ui.back()
        self.wait_page_ready()
        self.wait_page1(1)
        self.grid_goto(3)
        self.set_answer(2, 1, 1)
        self.open_grid()
        cells, tree = self.grid_statuses([1, 2, 3])
        self.check(cells.get(1) == "已答完", "第 1 题状态变化: %r" % cells.get(1))
        self.check(cells.get(2) == "未答", "第 2 题状态变化: %r" % cells.get(2))
        self.check(cells.get(3) == "答了未答完",
                   "第 3 题状态 %r != 答了未答完（期望绿）" % cells.get(3))
        shot2 = self.shot(rec, "05_grid_states")
        self.save_ui(rec, "05_grid_states")
        self.wb_check(rec, shot2, "grid_page")
        colours.append(self.grid_colour_check(shot2, tree, 1, "COMPLETE"))
        colours.append(self.grid_colour_check(shot2, tree, 2, "NONE"))
        colours.append(self.grid_colour_check(shot2, tree, 3, "PARTIAL"))
        rec["data"]["grid_cells"] = cells
        rec["data"]["colours"] = colours
        rec["detail"] = ("蓝=已答完/红=未答/绿=答了未答完 均以 contentDescription"
                         " 与截图取色双重验证")
        # 当前已在题号页：直接跳到第 27 页（长文）
        self.grid_jump_to(27)

    def _step_long_page(self, rec):
        ind = self.wait_on_main()
        self.check(ind == (27, 28), "跳题后题号 %r != (27, 28)" % (ind,))
        self.verify_page(26, self.content, len(self.questions))
        body = self.content[26][2]
        rec["data"]["body_len"] = len(body)
        rec["data"]["body_newlines"] = body.count("\n")
        self.check(body.count("\n") == 8 and "\n\n" in body,
                   "第 27 行正文数据本身不是 8 个换行/无连续空行")
        # 记录期望/实际长文（回到顶部再取 card_body，视口外的节点不会被 dump）
        self.scroll_to_top()
        self.save_text(rec, "long_page_expected.txt", body)
        tree = self.save_ui(rec, "06_long_page_top")
        node = tree.find_one(rid_contains="card_body")
        self.check(node is not None, "第 27 页顶部缺少 card_body")
        self.save_text(rec, "long_page_actual.txt", node.text)
        self.check(node.text == body,
                   "第 27 页正文与原文不一致（期望 %d 字符/8 换行，实际 %d 字符）"
                   % (len(body), len(node.text)))
        scrollables = tree.find(scrollable=True)
        self.check(scrollables, "第 27 页找不到可滚动容器（长文必须可滚动）")
        top_y = node.bounds[1]
        shot_top = self.shot(rec, "06_long_page_top")
        self.wb_check(rec, shot_top, "long_page")
        # 滚动到底：可见节点变化 + 三个小题全部可达
        for _ in range(4):
            self.ui.scroll_vertical(down=True, ratio=0.6)
            time.sleep(0.4)
        tree2 = self.ui.dump()
        node2 = tree2.find_one(rid_contains="card_body")
        moved = (node2 is None) or (node2.bounds[1] < top_y)
        self.check(moved, "滚动后正文未移动（y=%d，节点=%r）"
                   % (top_y, None if node2 is None else node2.bounds))
        self.shot(rec, "07_long_page_bottom")
        self.save_ui(rec, "07_long_page_bottom")
        states = self.collect_question_states(3)
        self.check(set(states) == {1, 2, 3},
                   "滚动到底后仍不能看到全部 3 个小题：%r" % (sorted(states),))
        bottom_y = None if node2 is None else node2.bounds[1]
        self.scroll_to_top()
        rec["detail"] = ("第 27 页正文 %d 字、%d 处换行（含连续空行）逐字一致；"
                         "可滚动到底（正文节点 y %d→%r），三个小题全部可达"
                         % (len(body), body.count("\n"), top_y, bottom_y))

    def _step_autosave_restore(self, rec):
        before = self.page_indicator()
        self.check(before == (27, 28), "恢复测试前应在第 27 页，实际 %r" % (before,))
        self.ui.force_stop(PKG)
        time.sleep(1.0)
        self.ui.start_activity(MAIN)
        self.wait_page_ready(30)
        self.wait_page1(27)
        after = self.page_indicator()
        self.check(after == (27, 28),
                   "force-stop 重启后未回到第 27 页，实际 %r" % (after,))
        # 第 1 页答案恢复
        self.grid_goto(1)
        states = self.collect_question_states(3)
        self.check(states == {1: 1, 2: 0, 3: 1},
                   "重启后第 1 页答案 %r != {1:1, 2:0, 3:1}" % (states,))
        # 第 3 页部分答案恢复
        self.open_grid()
        cells = self.grid_cells()
        self.check(cells.get(3) == "答了未答完",
                   "重启后第 3 题状态 %r != 答了未答完" % cells.get(3))
        self.check(cells.get(1) == "已答完",
                   "重启后第 1 题状态 %r != 已答完" % cells.get(1))
        self.ui.back()
        self.wait_page_ready()
        self.wait_page1(1)
        rec["detail"] = ("force-stop 后重新启动回到第 27 页；第 1 页答案与第 3 页"
                         "部分作答状态均恢复")

    def _step_export_byte_exact(self, rec):
        # 回到第 1 页，保证当前页状态与导出内容无关但界面稳定
        self.grid_goto(1)
        expected, answers = self.expected_export()
        rec["data"]["answers"] = [
            ["是" if v == 1 else "否" if v == 0 else None for v in row]
            for row in answers]
        actual = self.export_and_compare(
            rec, "export_primary.csv", expected,
            "export_primary_expected.csv", "export_primary_actual.csv")
        self.check(len(actual) == len(expected), "导出大小不一致")
        # 结束后关闭对话框（export_and_compare 已关闭）
        rec["detail"] = (rec["detail"] + "；含未答空字段与 "
                         "A 列含逗号行的引号转义")

    def _step_export_cancel(self, rec):
        before = self.page_indicator()
        self.tap_visible(lambda t: t.find_one(rid_contains="btn_export"),
                         "导出按钮")
        self.ui.wait_activity("documentsui", timeout=20)
        time.sleep(1.0)
        self.ui.back()  # 取消保存
        deadline = time.time() + 15
        act = ""
        while time.time() < deadline:
            act = self.ui.current_activity()
            if PKG in act:
                break
            time.sleep(0.4)
        self.check(PKG in act,
                   "取消导出后未回到应用界面（当前 %r）" % act)
        self.wait_page_ready(15)
        # 不应出现成功/失败对话框
        tree = self.ui.dump()
        for node in tree.nodes:
            self.check("导出成功" not in node.text and "导出失败" not in node.text,
                       "取消导出却出现结果对话框: %r" % node.text)
        self.check(self.page_indicator() == before,
                   "取消导出后页码变化")
        rec["detail"] = "取消导出安静返回、无成功/失败提示、页码不变"
        self.shot(rec, "08_export_cancelled")

    def _step_rotation(self, rec):
        before_path = os.path.join(ARTIFACTS, "rotation_before.png")
        self.ui.screenshot(before_path)
        size_before = png_size(before_path)
        self.ui.shell("settings", "put", "system", "accelerometer_rotation", "0")
        self.ui.shell("settings", "put", "system", "user_rotation", "1")
        time.sleep(2.0)
        path = os.path.join(SHOTS, "09_rotation_landscape_request.png")
        self.ui.screenshot(path)
        rec["evidence"].append(os.path.relpath(path, APP_ROOT))
        size = png_size(path)
        self.check(size[0] < size[1],
                   "请求横屏后截图仍非竖屏尺寸 %r（screenOrientation 未锁定？）"
                   % (size,))
        self.check(self.page_indicator() is not None, "旋转后界面异常")
        self.ui.shell("settings", "put", "system", "user_rotation", "0")
        self.ui.shell("settings", "put", "system", "accelerometer_rotation", "1")
        time.sleep(1.0)
        rec["detail"] = "请求旋转到横屏后截图仍为竖屏 %r（前 %r），固定竖屏生效" % (
            size, size_before)

    def _step_boundaries(self, rec):
        self.grid_goto(28)
        self.check(not self.button_enabled("btn_next"),
                   "最后一页「下一题」应禁用")
        self.nav("next")
        time.sleep(0.6)
        self.check(self.page_indicator() == (28, 28),
                   "点击禁用的下一题后页码变化")
        self.grid_goto(1)
        self.check(not self.button_enabled("btn_prev"),
                   "第 1 页「上一题」应禁用")
        rec["detail"] = "第 1 页上一题禁用、第 28 页下一题禁用；点击无效不越界"

    def _step_white_balance(self, rec):
        results = {}
        for name in ("01_import_page", "02_main_page1", "05_grid_states",
                     "06_long_page_top"):
            path = os.path.join(SHOTS, name + ".png")
            if not os.path.isfile(path):
                raise CheckFailure("白平衡截图缺失: %s" % name)
            res = self.wb_check(rec, path, name)
            results[name] = {
                "sum": res["sum"],
                "max_deviation_percent": round(res["max_deviation_percent"], 3),
                "deviation_percent": {k: round(v, 3)
                                      for k, v in res["deviation_percent"].items()},
            }
        rec["data"]["results"] = results
        rec["detail"] = "；".join(
            "%s: 最大偏差 %.2f%%" % (k, v["max_deviation_percent"])
            for k, v in results.items())

    # -- flow: translate (v1.1-R16) ---------------------------------
    def flow_translate(self):
        with self.flow("translate", "v1.1 本地词典翻译：中→英（第1页/第27页长文）、"
                                    "英→中（合成英文示例）、弹窗可滚动/复制/关闭"):
            self.step("device", "设备/安装检查", self._step_device, critical=True)
            self.step("setup_zh", "导入中文样例并进入第 1 页",
                      self._step_translate_setup_zh, critical=True)
            self.step("zh_en_page1", "第 1 页：标题含「中 → 英」、译文含拉丁字母、"
                                     "可滚动、复制、关闭",
                      self._step_translate_zh_en, critical=True)
            self.step("zh_en_long", "第 27 页长文翻译不崩、可关闭",
                      self._step_translate_long, critical=True)
            self.step("en_zh_synthetic", "合成英文内容+2列规则：标题含「英 → 中」、"
                                         "译文含 CJK",
                      self._step_translate_en_zh, critical=True)
            self.step("white_balance", "翻译弹窗/长文翻译界面白平衡 ≤3%",
                      self._step_translate_wb)

    def _step_translate_setup_zh(self, rec):
        self.launch_fresh_import()
        self.push_file(CONTENT_SAMPLE, "content_input_sample.csv")
        self.push_file(RULE_SAMPLE, "rule_input_sample.csv")
        self.import_file("content", "content_input_sample.csv", "已导入 28 行")
        self.import_file("rule", "rule_input_sample.csv", "已导入 3 个小题")
        self.tap_start()
        self.verify_page(0, self.content, len(self.questions))
        rec["detail"] = "中文样例已导入并进入第 1 页（3 小题）"

    def _step_translate_zh_en(self, rec):
        title, text, tree = self.open_translate_dialog()
        rec["data"]["title"] = title
        rec["data"]["result_len"] = len(text)
        rec["data"]["result_head"] = text[:120]
        self.check("本地翻译" in title, "弹窗标题缺少「本地翻译」: %r" % title)
        self.check("中 → 英" in title, "弹窗标题未含「中 → 英」: %r" % title)
        self.check(bool(text.strip()), "译文为空")
        self.check(LATIN_RE.search(text) is not None,
                   "译文不含拉丁字母（中→英 直接翻译）: %r" % short(text, 200))
        structure = self.verify_translate_dialog_structure(tree)
        rec["data"]["structure"] = structure
        self.scroll_translate_dialog(tree)
        shot = self.shot(rec, "13_translate_zh_en")
        self.wb_check(rec, shot, "translate_zh_en")
        toast = self.tap_copy_translation()
        rec["data"]["copy_toast_seen"] = toast
        self.close_translate_dialog()
        self.check(self.page_indicator() == (1, 28),
                   "复制/关闭翻译弹窗后页码变化")
        # 再打开一次专门验证「关闭」按钮
        title2, _text2, _tree2 = self.open_translate_dialog()
        self.check("中 → 英" in title2, "第二次打开翻译弹窗方向异常: %r" % title2)
        closed = self.close_translate_dialog()
        self.check(closed, "「关闭」按钮未关闭弹窗")
        self.check(self.page_indicator() == (1, 28), "关闭翻译弹窗后页码变化")
        rec["detail"] = ("标题=%r；译文 %d 字含拉丁字母；SView=%s；滚动正常；"
                         "复制按钮可点（Toast观察到=%s）；关闭正常"
                         % (title, len(text), structure.get("sv_translate"),
                            toast))

    def _step_translate_long(self, rec):
        self.grid_goto(27)
        title, text, tree = self.open_translate_dialog()
        rec["data"]["title"] = title
        rec["data"]["result_len"] = len(text)
        self.check("本地翻译" in title, "长文页弹窗标题缺少「本地翻译」: %r" % title)
        self.check("中 → 英" in title,
                   "第 27 页（中文长文为主）方向应为中→英，实际: %r" % title)
        self.check(bool(text.strip()), "第 27 页译文为空")
        self.verify_translate_dialog_structure(tree)
        shot = self.shot(rec, "14_translate_long_page")
        self.wb_check(rec, shot, "translate_long_page")
        self.close_translate_dialog()
        self.check(self.page_indicator() == (27, 28),
                   "第 27 页翻译关闭后页码变化")
        rec["detail"] = "第 27 页长文翻译弹窗正常（%r，译文 %d 字），关闭后仍在第 27 页" % (
            title, len(text))

    def _step_translate_en_zh(self, rec):
        en_path = write_csv(os.path.join(SYNTH, "content_en_2rows.csv"),
                            EN_CONTENT_2ROWS)
        rule_path = write_csv(os.path.join(SYNTH, "rule_2col.csv"),
                              [["占位", "唯一小题（是否）"]])
        self.push_file(en_path, "content_en_2rows.csv")
        self.push_file(rule_path, "rule_2col.csv")
        self.launch_fresh_import()
        self.import_file("content", "content_en_2rows.csv", "已导入 2 行")
        self.import_file("rule", "rule_2col.csv", "已导入 1 个小题")
        ind = self.tap_start()
        self.check(ind == (1, 2), "英文合成数据应显示 1/2 题，实际 %r" % (ind,))
        title, text, tree = self.open_translate_dialog()
        rec["data"]["title"] = title
        rec["data"]["result_head"] = text[:120]
        self.check("本地翻译" in title, "弹窗标题缺少「本地翻译」: %r" % title)
        self.check("英 → 中" in title, "弹窗标题未含「英 → 中」: %r" % title)
        self.check(CJK_RE.search(text) is not None,
                   "译文不含 CJK（英→中）: %r" % short(text, 200))
        self.verify_translate_dialog_structure(tree)
        shot = self.shot(rec, "15_translate_en_zh")
        self.wb_check(rec, shot, "translate_en_zh")
        self.close_translate_dialog()
        rec["detail"] = "合成英文内容（2 行）→ 标题=%r，译文含中文" % title

    def _step_translate_wb(self, rec):
        results = {}
        for name in ("13_translate_zh_en", "14_translate_long_page",
                     "15_translate_en_zh"):
            path = os.path.join(SHOTS, name + ".png")
            if not os.path.isfile(path):
                raise CheckFailure("白平衡截图缺失: %s" % name)
            res = self.wb_check(rec, path, name)
            results[name] = {
                "sum": res["sum"],
                "max_deviation_percent": round(res["max_deviation_percent"], 3),
            }
        rec["data"]["results"] = results
        rec["detail"] = "；".join("%s: 最大偏差 %.2f%%"
                                  % (k, v["max_deviation_percent"])
                                  for k, v in results.items())

    # -- flow: import_annotated (v1.1-R17) --------------------------
    def flow_import_annotated(self):
        with self.flow("import_annotated", "v1.1 导入已标注数据：回填/重启保持/"
                                           "4 类错误/取消"):
            self.step("device", "设备/安装检查", self._step_device, critical=True)
            self.step("setup_baseline", "导入样例作答后导出基准 CSV",
                      self._step_import_setup_baseline, critical=True)
            self.step("change_answers", "改动/清空答案（与基准 CSV 不同）",
                      self._step_import_change_answers, critical=True)
            self.step("import_success", "菜单导入基准 CSV：确认→成功弹窗→"
                                        "答案/进度/题号页恢复",
                      self._step_import_success, critical=True)
            self.step("restart", "force-stop 重启后导入的答案仍在",
                      self._step_import_restart)
            self.step("bad_rows", "行数不符 → 明确错误且答案不变",
                      self._step_import_bad_rows)
            self.step("bad_cols", "列数不符 → 明确错误且答案不变",
                      self._step_import_bad_cols)
            self.step("bad_value", "非法值 2 → 明确错误且答案不变",
                      self._step_import_bad_value)
            self.step("bad_seq", "序号篡改 → 明确错误且答案不变",
                      self._step_import_bad_seq)
            self.step("unchanged_export", "4 类错误后重新导出 = 基准 CSV（逐字节）",
                      self._step_import_unchanged_export)
            self.step("cancel", "取消选择：无提示、无变化",
                      self._step_import_cancel)
            self.step("white_balance", "菜单/导入弹窗截图白平衡 ≤3%",
                      self._step_import_wb)

    def _step_import_setup_baseline(self, rec):
        self.launch_fresh_import()
        self.push_file(CONTENT_SAMPLE, "content_input_sample.csv")
        self.push_file(RULE_SAMPLE, "rule_input_sample.csv")
        self.import_file("content", "content_input_sample.csv", "已导入 28 行")
        self.import_file("rule", "rule_input_sample.csv", "已导入 3 个小题")
        self.tap_start()
        self.verify_page(0, self.content, len(self.questions))
        # 基准答案：第 1 页 [是,否,未答]，第 2 页 [是,未答,未答]，其余未答
        self.set_answer(0, 1, 1)
        self.set_answer(0, 2, 0)
        self.grid_goto(2)
        self.set_answer(1, 1, 1)
        self.grid_goto(1)
        expected, answers = self.expected_export()
        actual = self.export_and_compare(
            rec, "import_src.csv", expected,
            "import_src_expected.csv", "import_src_actual.csv")
        self.import_baseline_answers = [[v for v in row] for row in answers]
        self.import_baseline_bytes = actual
        rec["data"]["baseline_export"] = {
            "bytes": len(actual), "sha256": sha256_bytes(actual)}
        rec["data"]["baseline_answers"] = [
            ["是" if v == 1 else "否" if v == 0 else None for v in row]
            for row in answers]
        rec["detail"] = ("基准 CSV 导出逐字节一致：%d 字节 sha256=%s；"
                         "答案=第1页[1,0,空] 第2页[1,空,空]"
                         % (len(actual), sha256_bytes(actual)[:16]))

    def _step_import_change_answers(self, rec):
        self.grid_goto(1)
        self.set_answer(0, 1, 0)      # 是 -> 否（改动）
        self.set_answer(0, 3, 1)      # 未答 -> 是（新增）
        self.grid_goto(2)
        self.set_answer(1, 1, None)   # 已答 -> 再点取消（清空）
        self.grid_goto(1)
        baseline = self.import_baseline_answers
        changed = 0
        for i in range(len(baseline)):
            for j in range(len(baseline[i])):
                if self.answers.get((i, j)) != baseline[i][j]:
                    changed += 1
        self.check(changed >= 3,
                   "改动后应至少有 3 处与基准不同，实际 %d" % changed)
        rec["data"]["changed_cells"] = changed
        rec["detail"] = "已改动/清空 %d 处答案，当前与基准 CSV 不同" % changed

    def _step_import_success(self, rec):
        ok, message, confirmed, _tree = self.import_annotated_file(
            "import_src.csv", rec=rec, menu_shot="16_import_menu",
            confirm_shot="17_import_confirm")
        self.check(confirmed, "已有答案时应先弹「覆盖当前全部答案」确认弹窗")
        self.check(ok, "导入已标注数据失败：%r" % message)
        self.shot(rec, "18_import_success")
        baseline = self.import_baseline_answers
        expected_unanswered = self.count_none(baseline)
        self.check("已导入 28 行答案" in message,
                   "成功弹窗未显示「已导入 28 行答案」: %r" % short(message, 300))
        self.check(("未答 %d 个" % expected_unanswered) in message,
                   "成功弹窗未答数不符（期望 %d）: %r"
                   % (expected_unanswered, short(message, 300)))
        rec["data"]["success_message"] = message
        rec["data"]["confirmed"] = confirmed
        self.dismiss_dialog()
        # 恢复答案跟踪矩阵为基准
        self.set_tracker(baseline)
        states = self.collect_question_states(len(self.questions))
        self.check(states == self.expected_states(baseline, 0),
                   "导入成功后第 1 页答案 %r != %r"
                   % (states, self.expected_states(baseline, 0)))
        tree = self.ui.dump()
        progress = tree.find_one(rid_contains="tv_answered_progress")
        self.check(progress is not None and "已答 2 / 3" in progress.text,
                   "导入成功后进度显示不符: %r"
                   % (None if progress is None else progress.text))
        self.open_grid()
        cells = self.grid_cells()
        self.check(cells.get(1) == "答了未答完",
                   "导入成功后第 1 题状态 %r != 答了未答完" % cells.get(1))
        self.check(cells.get(2) == "答了未答完",
                   "导入成功后第 2 题状态 %r != 答了未答完" % cells.get(2))
        self.ui.back()
        self.wait_page_ready()
        rec["detail"] = ("确认弹窗→导入成功：%r；第 1 页答案/进度(已答 2/3)/"
                         "题号页状态均恢复" % short(message, 200))

    def _step_import_restart(self, rec):
        self.ui.force_stop(PKG)
        time.sleep(1.0)
        self.ui.start_activity(MAIN)
        self.wait_page_ready(30)
        self.wait_page1(1)
        baseline = self.import_baseline_answers
        states = self.collect_question_states(len(self.questions))
        self.check(states == self.expected_states(baseline, 0),
                   "重启后第 1 页答案 %r != %r"
                   % (states, self.expected_states(baseline, 0)))
        self.open_grid()
        cells = self.grid_cells()
        self.check(cells.get(1) == "答了未答完"
                   and cells.get(2) == "答了未答完",
                   "重启后题号页状态异常: 1=%r 2=%r"
                   % (cells.get(1), cells.get(2)))
        self.ui.back()
        self.wait_page_ready()
        rec["detail"] = "force-stop 重启后：第 1 页答案与题号页状态均保持（已自动保存）"

    def _make_bad_answer_csvs(self):
        """从基准导出的 CSV 派生 4 类非法文件（行数/列数/非法值/序号）。"""
        records = ge.parse_all(self.import_baseline_bytes.decode("utf-8"))
        self.check(len(records) == 28 and all(len(r) == 4 for r in records),
                   "基准 CSV 结构异常: %d 行" % len(records))
        variants = {}
        variants["import_bad_rows.csv"] = [list(r) for r in records[:-1]]
        cols = [list(r) for r in records]
        cols[0] = cols[0][:-1]
        variants["import_bad_cols.csv"] = cols
        vals = [list(r) for r in records]
        vals[0][2] = "2"
        variants["import_bad_value.csv"] = vals
        seqs = [list(r) for r in records]
        seqs[4][0] = "TAMPERED-SEQ"
        variants["import_bad_seq.csv"] = seqs
        pushed = {}
        for name, rows in variants.items():
            local = write_csv(os.path.join(SYNTH, name), rows)
            pushed[name] = self.push_file(local, name)
        return pushed

    def _ensure_bad_answer_csvs(self):
        if not hasattr(self, "_bad_answer_csvs"):
            self._bad_answer_csvs = self._make_bad_answer_csvs()
        return self._bad_answer_csvs

    def _import_expect_failure(self, filename, must_contain, rec, shot_name):
        ok, message, confirmed, _tree = self.import_annotated_file(
            filename, rec=rec)
        self.check(confirmed, "已有答案时应先弹覆盖确认弹窗")
        self.check(not ok, "应导入失败却显示成功: %r" % short(message, 300))
        for part in must_contain:
            self.check(part in message,
                       "错误信息未包含 %r：%r" % (part, short(message, 300)))
        if shot_name:
            self.shot(rec, shot_name)
        rec["data"]["error_message"] = message
        self.dismiss_dialog()
        self.check_answers_unchanged(self.import_baseline_answers, pages=(0, 1))
        rec["detail"] = "错误弹窗：%r；答案保持不变" % short(message, 240)

    def _step_import_bad_rows(self, rec):
        self._ensure_bad_answer_csvs()
        self._import_expect_failure(
            "import_bad_rows.csv",
            ["已标注数据行数为 27", "与当前内容表 28 行不一致"],
            rec, "19_import_error_rows")

    def _step_import_bad_cols(self, rec):
        self._ensure_bad_answer_csvs()
        self._import_expect_failure(
            "import_bad_cols.csv", ["第 1 行列数为 3", "应为 4 列"],
            rec, "20_import_error_cols")

    def _step_import_bad_value(self, rec):
        self._ensure_bad_answer_csvs()
        self._import_expect_failure(
            "import_bad_value.csv",
            ["第 1 行第 2 个答案", "只能为 1、0 或空", "「2」"],
            rec, "21_import_error_value")

    def _step_import_bad_seq(self, rec):
        self._ensure_bad_answer_csvs()
        self._import_expect_failure(
            "import_bad_seq.csv", ["第 5 行序号与内容表不一致"],
            rec, "22_import_error_seq")

    def _step_import_unchanged_export(self, rec):
        self.grid_goto(1)
        expected, answers = self.expected_export()
        actual = self.export_and_compare(
            rec, "import_after_errors.csv", expected,
            "import_after_errors_expected.csv",
            "import_after_errors_actual.csv")
        self.check(actual == self.import_baseline_bytes,
                   "4 类错误导入后重新导出的 CSV 与基准 CSV 不一致（答案被改变）")
        rec["data"]["after_errors_sha256"] = sha256_bytes(actual)
        rec["data"]["baseline_sha256"] = sha256_bytes(self.import_baseline_bytes)
        rec["detail"] = ("4 类错误导入后重新导出与基准 CSV 逐字节一致：%d 字节 "
                         "sha256=%s" % (len(actual), sha256_bytes(actual)[:16]))

    def _step_import_cancel(self, rec):
        before = self.page_indicator()
        baseline = self.import_baseline_answers
        states_before = self.collect_question_states(len(self.questions))
        self.check(states_before == self.expected_states(baseline, 0),
                   "取消前答案异常")
        self.start_import_annotated(rec=None)
        self.ui.wait_activity("documentsui", timeout=20)
        time.sleep(1.0)
        self.ui.back()  # 取消文件选择
        deadline = time.time() + 15
        act = ""
        while time.time() < deadline:
            act = self.ui.current_activity()
            if PKG in act:
                break
            time.sleep(0.4)
        self.check(PKG in act, "取消后未回到应用界面（当前 %r）" % act)
        self.wait_page_ready(15)
        time.sleep(1.2)
        tree = self.ui.dump()
        for node in tree.nodes:
            self.check("导入成功" not in node.text
                       and "导入已标注数据失败" not in node.text,
                       "取消导入后出现结果弹窗: %r" % short(node.text))
        self.check(self.page_indicator() == before, "取消导入后页码变化")
        after = self.collect_question_states(len(self.questions))
        self.check(after == states_before, "取消导入后答案变化: %r" % (after,))
        shot = self.shot(rec, "23_import_cancelled")
        rec["detail"] = "取消文件选择：无任何结果弹窗、页码与答案均无变化"

    def _step_import_wb(self, rec):
        results = {}
        for name in ("16_import_menu", "17_import_confirm", "18_import_success",
                     "19_import_error_rows", "20_import_error_cols",
                     "21_import_error_value", "22_import_error_seq"):
            path = os.path.join(SHOTS, name + ".png")
            if not os.path.isfile(path):
                continue
            res = self.wb_check(rec, path, name)
            results[name] = {
                "sum": res["sum"],
                "max_deviation_percent": round(res["max_deviation_percent"], 3),
            }
        self.check(results, "导入已标注数据流程没有可用的白平衡截图")
        rec["data"]["results"] = results
        rec["detail"] = "；".join("%s: 最大偏差 %.2f%%"
                                  % (k, v["max_deviation_percent"])
                                  for k, v in results.items())

    # -- flow: translate_nmt (v2.0-R18) -----------------------------
    def flow_translate_nmt(self):
        with self.flow("translate_nmt",
                       "v2.0 离线神经翻译（opus-mt int8 ONNX）：进度框/相似度+结构断言/"
                       "确定性/第27页长文/取消/英→中/耗时"):
            self.step("device", "设备/安装检查", self._step_device, critical=True)
            self.step("setup_zh", "导入中文样例并进入第 1 页",
                      self._step_nmt_setup_zh, critical=True)
            self.step("page1_zh_en", "第 1 页 中→英：进度框→结果框，相似度≥0.78+"
                                     "结构断言+连续两次逐字相同（记录首次加载/翻译耗时）",
                      self._step_nmt_page1, critical=True)
            self.step("page27_zh_en", "第 27 页长文 中→英：进度可见、相似度≥0.85、"
                                      "记录耗时（超时 300s）",
                      self._step_nmt_page27, critical=True)
            self.step("timing", "性能：page1/page27 纯翻译耗时（模型已缓存、无截图取证开销）",
                      self._step_nmt_timing, critical=True)
            self.step("cancel", "翻译中取消：进度框关闭、无结果框、页面不变、"
                                "Toast「已取消翻译」",
                      self._step_nmt_cancel, critical=True)
            self.step("synthetic_en_zh", "合成英文数据 英→中：标题方向正确、"
                                         "相似度≥0.95、CJK 占比>0.5",
                      self._step_nmt_en_zh, critical=True)
            self.step("white_balance", "进度框/结果框截图白平衡 ≤3%",
                      self._step_nmt_wb)

    def _step_nmt_setup_zh(self, rec):
        self.launch_fresh_import()
        self.push_file(CONTENT_SAMPLE, "content_input_sample.csv")
        self.push_file(RULE_SAMPLE, "rule_input_sample.csv")
        self.import_file("content", "content_input_sample.csv", "已导入 28 行")
        self.import_file("rule", "rule_input_sample.csv", "已导入 3 个小题")
        self.tap_start()
        self.verify_page(0, self.content, len(self.questions))
        rec["data"]["expected_fixture_sha256"] = self.snapshot_nmt_fixtures(rec)
        rec["detail"] = "中文样例已导入并进入第 1 页；已快照 expected fixtures"

    def _step_nmt_page1(self, rec):
        data, _p, _r = self.nmt_translate_page(
            rec, 0, "zh_en", "24_nmt_page1_progress", "25_nmt_page1_result",
            min_similarity=0.78, min_latin_ratio=0.7)
        # 确定性：同页连续翻译两次（关闭结果框后再翻），两次实际输出必须逐字相同
        data2, _p2, _r2 = self.nmt_translate_page(
            rec, 0, "zh_en", "24b_nmt_page1_repeat_progress",
            "25b_nmt_page1_repeat_result",
            min_similarity=0.78, min_latin_ratio=0.7)
        deterministic = data2["actual_sha256"] == data["actual_sha256"]
        self.check(deterministic,
                   "同一页连续两次翻译输出不一致：%s vs %s"
                   % (data["actual_sha256"][:16], data2["actual_sha256"][:16]))
        data["deterministic_repeat_identical"] = deterministic
        data["repeat"] = {k: data2[k] for k in
                          ("similarity", "exact_match", "actual_len",
                           "actual_sha256", "timings")}
        rec["data"]["page1"] = data
        t = data["timings"]
        rec["detail"] = ("第 1 页：标题=%r；相似度 %.4f（阈值 0.78）、exact_match=%s、"
                         "长度比 %.3f、拉丁字母占比 %.3f；两次翻译逐字相同=%s；"
                         "进度出现 %.2fs、结果 %.2fs、模型加载约 %s；进度初始文案=%r"
                         % (data["title"], data["similarity"], data["exact_match"],
                            data["length_ratio"], data["latin_ratio"],
                            deterministic,
                            t["click_to_progress_s"], t["click_to_result_s"],
                            t.get("model_loading_s"),
                            data.get("progress_first_text")))

    def _step_nmt_page27(self, rec):
        self.grid_goto(27)
        data, _p, _r = self.nmt_translate_page(
            rec, 26, "zh_en", "26_nmt_page27_progress", "27_nmt_page27_result",
            min_similarity=0.85)
        rec["data"]["page27"] = data
        t = data["timings"]
        self.check(self.page_indicator() == (27, 28), "第 27 页翻译后页码变化")
        self.check(data["progress_visible"], "第 27 页翻译未观察到进度框（进度截图见证据）")
        rec["detail"] = ("第 27 页长文：标题=%r；相似度 %.4f（阈值 0.85）、"
                         "exact_match=%s、长度比 %.3f；进度框可见、可关闭；"
                         "进度出现 %.2fs、结果 %.2fs、模型加载约 %s"
                         % (data["title"], data["similarity"], data["exact_match"],
                            data["length_ratio"], t["click_to_progress_s"],
                            t["click_to_result_s"], t.get("model_loading_s")))

    def _step_nmt_cancel(self, rec):
        before = self.page_indicator()
        last_error = None
        for attempt in (1, 2, 3):
            tree = self.ui.dump()
            if tree.find_one(rid_contains="tv_translate_result") is not None:
                self.close_translate_result()
            btn_before = tree.find_one(rid_contains="btn_translate")
            self.check(btn_before is not None and btn_before.enabled,
                       "点击翻译前按钮不可用（上一步未收尾？）")
            t_click = time.time()
            self.click_translate()
            progress_frame = self._progress_dialog_frame(timeout=15)
            if progress_frame is not None:
                # 确认进度框窗口后再稍等/截图（首帧绘制可能滞后于窗口 frame）
                time.sleep(0.6)
                self.shot(rec, "28_nmt_cancel_progress")
            if progress_frame is None:
                last_error = "未捕捉到进度框窗口（可能翻译已完成）"
                tree = self.ui.dump()
                if tree.find_one(rid_contains="tv_translate_result") is not None:
                    self.close_translate_result()
                continue
            t_progress = time.time()
            base_point = self._cancel_button_point(progress_frame)
            cancelled = False
            for dx, dy in ((0, 0), (0, -28), (0, 28), (-40, 0), (40, 0),
                           (-40, -28), (40, 28)):
                self.ui.tap_xy(base_point[0] + dx, base_point[1] + dy)
                time.sleep(0.45)
                if not self._app_dialog_frames():
                    cancelled = True
                    break
            t_cancel = time.time()
            if not cancelled:
                last_error = ("点击取消后进度框仍存在（frame=%r）" % (progress_frame,))
                tree = self.ui.dump()
                if tree.find_one(rid_contains="tv_translate_result") is not None:
                    self.close_translate_result()
                continue
            # 取消成功：3s 内确认无结果框（含迟到复查），并检测 Toast 窗口
            toast_window_seen = False
            result_seen = False
            deadline = time.time() + 3.0
            while time.time() < deadline:
                try:
                    win = self.ui.dumpsys("window", "windows")
                    if "Toast" in win:
                        toast_window_seen = True
                except uilib.UiError:
                    pass
                if any((f[3] - f[1]) > 650 for f in self._app_dialog_frames()):
                    result_seen = True
                time.sleep(0.25)
            # UI 已静止 → dump 最终确认
            final_tree = self.ui.dump()
            dump_result_seen = (final_tree.find_one(rid_contains="tv_translate_result")
                                is not None
                                or final_tree.find_one(contains="本地神经翻译") is not None)
            toast_text_seen = (final_tree.find_one(contains="已取消翻译") is not None)
            self.check(not result_seen and not dump_result_seen,
                       "取消后仍出现翻译结果框")
            self.check(self.page_indicator() == before, "取消后页码变化")
            btn = final_tree.find_one(rid_contains="btn_translate")
            self.check(btn is not None and btn.enabled, "取消后「翻译」按钮未恢复可用")
            self.shot(rec, "29_nmt_cancelled")
            rec["data"]["cancel"] = {
                "attempts": attempt,
                "progress_frame": list(progress_frame),
                "cancel_point": list(base_point),
                "click_to_progress_s": round(t_progress - t_click, 2),
                "click_to_cancel_s": round(t_cancel - t_click, 2),
                "toast_window_seen": toast_window_seen,
                "toast_text_seen": toast_text_seen,
            }
            rec["detail"] = (
                "取消成功（第 %d 次尝试）：进度框 frame=%r 出现于点击后 %.2fs，"
                "点取消后进度框消失；3s 复查无结果框、页面仍 %r、翻译按钮恢复；"
                "Toast 窗口检测=%s / 文本检测=%s（uiautomator 对 Toast 支持有限）"
                % (attempt, progress_frame, t_progress - t_click, before,
                   toast_window_seen, toast_text_seen))
            return
        raise CheckFailure("取消翻译验证失败（重试 3 次）：%s" % last_error)

    def _measure_one_translation(self, timeout=300.0):
        """无取证截图的纯耗时测量：点击翻译 → 轮询结果对话框窗口出现，记录秒数并关闭。"""
        tree = self.ui.dump()
        if tree.find_one(rid_contains="tv_translate_result") is not None:
            self.close_translate_result()
        t0 = time.time()
        self.click_translate()
        t_clicked = time.time()
        deadline = time.time() + timeout
        seen_result = False
        while time.time() < deadline:
            if any((f[3] - f[1]) > 650 for f in self._app_dialog_frames()):
                seen_result = True
                break
            time.sleep(0.1)
        elapsed = time.time() - t_clicked
        self.check(seen_result, "纯耗时测量：%.1fs 内未出现结果对话框" % timeout)
        self.close_translate_result()
        return round(elapsed, 2), round(t_clicked - t0, 2)

    def _step_nmt_timing(self, rec):
        self.grid_goto(1)
        page1_s, click_s = self._measure_one_translation(timeout=180)
        self.grid_goto(27)
        page27_s, click_s2 = self._measure_one_translation(timeout=300)
        rec["data"]["timing"] = {
            "page1_cached_translate_s": page1_s,
            "page27_cached_translate_s": page27_s,
            "method": "点击翻译→dumpsys 轮询结果对话框出现（无取证截图；含小量轮询/点击开销）",
        }
        rec["detail"] = ("纯翻译耗时（模型已缓存、无截图取证开销）：第 1 页 %.2fs、"
                         "第 27 页 %.2fs；首轮（含模型加载）耗时见 page1_zh_en 步骤"
                         % (page1_s, page27_s))

    def _step_nmt_en_zh(self, rec):
        synth_dir = os.path.join(NMT_FIXTURES_DIR, "synthetic")
        content_path = os.path.join(synth_dir, "content_en.csv")
        rule_path = os.path.join(synth_dir, "rule_2col.csv")
        self.check(os.path.isfile(content_path) and os.path.isfile(rule_path),
                   "缺少 dev-data 生成的合成英文数据：%s / %s"
                   % (content_path, rule_path))
        with open(content_path, "rb") as fh:
            content_rows = ge.parse_all(ge.decode_bytes(fh.read()))
        with open(rule_path, "rb") as fh:
            rule_record = ge.parse_first_record(ge.decode_bytes(fh.read()))
        self.check(len(content_rows) == 2
                   and all(len(row) == 3 for row in content_rows),
                   "synthetic/content_en.csv 应为 2 行×3 列，实际 %r"
                   % ([len(r) for r in content_rows],))
        self.check(len(rule_record) >= 2,
                   "synthetic/rule_2col.csv 首行应至少 2 列（1 小题）")
        self.push_file(content_path, "content_en.csv")
        self.push_file(rule_path, "rule_2col.csv")
        self.launch_fresh_import()
        self.import_file("content", "content_en.csv", "已导入 2 行")
        self.import_file("rule", "rule_2col.csv", "已导入 1 个小题")
        ind = self.tap_start()
        self.check(ind == (1, 2), "英文合成数据应显示 1/2 题，实际 %r" % (ind,))
        old_content, old_questions = self.content, self.questions
        try:
            self.content = content_rows
            self.questions = rule_record[1:]
            data, _p, _r = self.nmt_translate_page(
                rec, 0, "en_zh", "30_nmt_en_zh_progress", "31_nmt_en_zh_result",
                min_similarity=0.95, min_cjk_ratio=0.5)
        finally:
            self.content, self.questions = old_content, old_questions
        rec["data"]["en_zh"] = data
        rec["data"]["en_zh_fixture_id"] = data.get("fixture_id")
        t = data["timings"]
        rec["detail"] = ("合成英文数据（fixtures/synthetic/content_en.csv 2 行 + 2 列规则）"
                         "英→中：标题=%r；相似度 %.4f（阈值 0.95）、exact_match=%s、"
                         "CJK 占比 %.3f（>0.5）；结果 %.2fs、模型加载约 %s"
                         % (data["title"], data["similarity"], data["exact_match"],
                            data["cjk_ratio"], t["click_to_result_s"],
                            t.get("model_loading_s")))

    def _step_nmt_wb(self, rec):
        results = {}
        for name in ("24_nmt_page1_progress", "25_nmt_page1_result",
                     "28_nmt_cancel_progress", "31_nmt_en_zh_result"):
            path = os.path.join(SHOTS, name + ".png")
            if not os.path.isfile(path):
                raise CheckFailure("白平衡截图缺失: %s" % name)
            res = self.wb_check(rec, path, name)
            results[name] = {"sum": res["sum"],
                             "max_deviation_percent": round(res["max_deviation_percent"], 3)}
        rec["data"]["results"] = results
        rec["detail"] = "；".join("%s: 最大偏差 %.2f%%"
                                  % (k, v["max_deviation_percent"])
                                  for k, v in results.items())

    # -- flow: dynamic columns --------------------------------------
    def flow_dynamic(self):
        with self.flow("dynamic", "动态列数：规则 6 列→5 小题/导出 6 列；"
                                  "规则 2 列→1 小题/导出 2 列"):
            self.step("synth_files", "生成合成 CSV（3×3/6 列规则、5×3/2 列规则）",
                      self._step_synth_files, critical=True)
            self.step("dyn6_import", "导入 3 行内容 + 6 列规则（5 小题）",
                      self._step_dyn6_import, critical=True)
            self.step("dyn6_answer_export", "作答并导出 3 行×6 列逐字节比对",
                      self._step_dyn6_export, critical=True)
            self.step("dyn2_import", "导入 5 行内容 + 2 列规则（1 小题）",
                      self._step_dyn2_import, critical=True)
            self.step("dyn2_answer_export", "作答并导出 5 行×2 列逐字节比对",
                      self._step_dyn2_export, critical=True)

    def _step_synth_files(self, rec):
        c3 = [["S-1", "标题一", "正文一"],
              ["S-2", "标题,二", "正文二\n第二行"],
              ["S-3", "标题三", "正文三"]]
        r6 = [["A列占位", "问题甲", "问题乙", "问题丙", "问题,丁", '问题"戊"'],
              ["这一行必须被忽略", "垃圾", "", "", "", ""]]
        c5 = [["S-%d" % i, "标题%d" % i, "正文%d" % i] for i in range(1, 6)]
        r2 = [["占位", "唯一小题（是否）"]]
        self.synth = {
            "content_3x3.csv": write_csv(os.path.join(SYNTH, "content_3x3.csv"), c3),
            "rule_6col.csv": write_csv(os.path.join(SYNTH, "rule_6col.csv"), r6),
            "content_5rows.csv": write_csv(os.path.join(SYNTH, "content_5rows.csv"), c5),
            "rule_2col.csv": write_csv(os.path.join(SYNTH, "rule_2col.csv"), r2),
            "content_2col.csv": write_csv(os.path.join(SYNTH, "content_2col.csv"),
                                          [["S-1", "只有两列"], ["S-2", "还是两列"]]),
            "content_empty.csv": os.path.join(SYNTH, "content_empty.csv"),
            "rule_1col.csv": write_csv(os.path.join(SYNTH, "rule_1col.csv"),
                                       [["只有A列占位"]]),
        }
        with open(self.synth["content_empty.csv"], "wb") as fh:
            pass  # 0 字节空文件
        for name, path in self.synth.items():
            self.push_file(path, name)
        # 异常导入流程单独运行时也需要用户样例（恢复正确导入用）
        self.push_file(CONTENT_SAMPLE, "content_input_sample.csv")
        self.push_file(RULE_SAMPLE, "rule_input_sample.csv")
        rec["detail"] = "合成数据写入 %s 并 push 到 %s" % (
            os.path.relpath(SYNTH, APP_ROOT), REMOTE_DL)

    def _step_dyn6_import(self, rec):
        self.launch_fresh_import()
        st = self.import_file("content", "content_3x3.csv", "已导入 3 行")
        self.check("已导入 3 行" in st["content"],
                   "内容表状态 %r 未显示 3 行" % st["content"])
        st = self.import_file("rule", "rule_6col.csv", "已导入 5 个小题")
        self.check("已导入 5 个小题" in st["rule"] and "6 列" in st["rule"],
                   "规则状态 %r 未显示 5 小题/6 列" % st["rule"])
        ind = self.tap_start()
        self.check(ind == (1, 3), "3 行内容应显示 1/3 题，实际 %r" % (ind,))
        self.dyn6_content = [["S-1", "标题一", "正文一"],
                             ["S-2", "标题,二", "正文二\n第二行"],
                             ["S-3", "标题三", "正文三"]]
        self.scroll_to_top()
        self.save_ui(rec, "10_dynamic6_page1")
        self.shot(rec, "10_dynamic6_page1")
        self.verify_page(0, self.dyn6_content, 5)
        rec["detail"] = "3 行内容 + 6 列规则 → 5 小题（页面 1/3）"

    def _step_dyn6_export(self, rec):
        # 第 1 页：1,0,None,1,0；第 2 页：None,1,...；第 3 页不答
        for q, v in ((1, 1), (2, 0), (3, None), (4, 1), (5, 0)):
            self.set_answer(0, q, v)
        self.nav("next")
        self.wait_page1(2)
        self.set_answer(1, 2, 1)
        old_content, old_questions = self.content, self.questions
        try:
            self.content = self.dyn6_content
            self.questions = ["问题甲", "问题乙", "问题丙", "问题,丁", '问题"戊"']
            expected, _ = self.expected_export()
            self.export_and_compare(
                rec, "export_dyn6.csv", expected,
                "export_dyn6_expected.csv", "export_dyn6_actual.csv")
        finally:
            self.content, self.questions = old_content, old_questions
        rec["data"]["rows"] = 3
        rec["data"]["columns"] = 6
        rec["detail"] = "3 行 × 6 列（5 小题）逐字节一致"

    def _step_dyn2_import(self, rec):
        self.launch_fresh_import()
        st = self.import_file("content", "content_5rows.csv", "已导入 5 行")
        self.check("已导入 5 行" in st["content"],
                   "内容表状态 %r 未显示 5 行" % st["content"])
        st = self.import_file("rule", "rule_2col.csv", "已导入 1 个小题")
        self.check("已导入 1 个小题" in st["rule"] and "2 列" in st["rule"],
                   "规则状态 %r 未显示 1 小题/2 列" % st["rule"])
        ind = self.tap_start()
        self.check(ind == (1, 5), "5 行内容应显示 1/5 题，实际 %r" % (ind,))
        self.dyn2_content = [["S-%d" % i, "标题%d" % i, "正文%d" % i]
                             for i in range(1, 6)]
        self.scroll_to_top()
        self.verify_page(0, self.dyn2_content, 1)
        rec["detail"] = "5 行内容 + 2 列规则 → 1 小题（页面 1/5）"

    def _step_dyn2_export(self, rec):
        self.set_answer(0, 1, 1)
        self.grid_goto(5)
        self.set_answer(4, 1, 0)
        old_content, old_questions = self.content, self.questions
        try:
            self.content = self.dyn2_content
            self.questions = ["唯一小题（是否）"]
            expected, _ = self.expected_export()
            self.export_and_compare(
                rec, "export_dyn2.csv", expected,
                "export_dyn2_expected.csv", "export_dyn2_actual.csv")
        finally:
            self.content, self.questions = old_content, old_questions
        rec["data"]["rows"] = 5
        rec["data"]["columns"] = 2
        rec["detail"] = "5 行 × 2 列（1 小题）逐字节一致"

    # -- flow: invalid imports --------------------------------------
    def flow_invalid(self):
        with self.flow("invalid", "异常导入：内容 2 列 / 空文件 / 规则 1 列 → "
                                  "中文错误、不崩溃、不影响已导入槽位"):
            self.step("synth_files", "生成异常测试文件", self._step_synth_files,
                      critical=True)
            self.step("invalid_content_2col", "内容表 2 列 → 明确中文错误",
                      self._step_invalid_content_2col, critical=True)
            self.step("invalid_content_empty", "内容表空文件 → 明确中文错误",
                      self._step_invalid_content_empty)
            self.step("invalid_rule_1col", "规则表 1 列 → 错误且内容槽位不受影响",
                      self._step_invalid_rule_1col)
            self.step("recover_after_errors", "重新导入正确文件后恢复正常",
                      self._step_recover_after_errors)

    def _step_invalid_content_2col(self, rec):
        self.launch_fresh_import()
        st = self.import_expect_error("content", "content_2col.csv",
                                      ["内容输入表格"])
        self.check("3 列" in st["error"], "错误信息未说明应为 3 列: %r"
                   % st["error"])
        self.check("已导入" not in st["content"],
                   "导入失败后内容槽位仍显示已导入: %r" % st["content"])
        self.shot(rec, "11_invalid_content_error")
        self.save_ui(rec, "11_invalid_content_error")
        rec["detail"] = "错误信息：%r" % short(st["error"], 200)

    def _step_invalid_content_empty(self, rec):
        st = self.import_expect_error("content", "content_empty.csv",
                                      ["内容输入表格为空"])
        self.check("为空" in st["error"], "空文件错误信息不符: %r" % st["error"])
        self.check(not st["start_enabled"],
                   "空文件导入失败后「开始标注」应为禁用")
        rec["detail"] = "错误信息：%r" % short(st["error"], 200)

    def _step_invalid_rule_1col(self, rec):
        # 先导入合法内容表，确认规则表失败不影响内容槽位
        st = self.import_file("content", "content_input_sample.csv", "已导入 28 行")
        self.check("已导入 28 行" in st["content"],
                   "合法内容表未导入成功: %r" % st["content"])
        st = self.import_expect_error("rule", "rule_1col.csv",
                                      ["规则输入表格首行至少需要 2 列"])
        self.check("已导入 28 行" in st["content"],
                   "规则表失败后内容槽位被影响: %r" % st["content"])
        self.check("已导入" not in st["rule"],
                   "规则表失败后规则槽位仍显示已导入: %r" % st["rule"])
        self.shot(rec, "12_invalid_rule_error")
        self.save_ui(rec, "12_invalid_rule_error")
        rec["detail"] = "错误信息：%r；内容槽位保持已导入 28 行，开始标注仍禁用" % short(
            st["error"], 200)

    def _step_recover_after_errors(self, rec):
        st = self.import_file("rule", "rule_input_sample.csv", "已导入 3 个小题")
        self.check(st["start_enabled"], "恢复后「开始标注」未启用")
        ind = self.tap_start()
        self.check(ind == (1, 28), "异常恢复后进入主界面题号异常: %r" % (ind,))
        self.check(self.ui.is_installed(PKG), "APP 进程异常")
        rec["detail"] = "异常导入后仍可正常导入正确文件并开始标注"

    # ==================================================================
    # report
    # ==================================================================
    def build_report(self):
        totals = {"PASS": 0, "FAIL": 0, "BLOCKED": 0, "SKIP": 0}
        for flow in self.results:
            for step in flow["steps"]:
                totals[step["status"]] = totals.get(step["status"], 0) + 1
        try:
            info = self.ui.device_info()
        except Exception:
            info = {}
        return {
            "started_at": self.started_at,
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "package": PKG,
            "apk": self.apk or "(auto)",
            "device": info,
            "adb": getattr(self.ui, "adb", None),
            "wb_threshold_percent": WB_THRESHOLD,
            "totals": totals,
            "pass": totals.get("FAIL", 0) == 0 and totals.get("BLOCKED", 0) == 0,
            "flows": self.results,
        }

    @staticmethod
    def write_markdown(report, path):
        lines = ["# E2E 结果摘要（自动生成）", "",
                 "- 开始: %s" % report["started_at"],
                 "- 结束: %s" % report["finished_at"],
                 "- 设备: %s" % report["device"],
                 "- APK: %s" % report["apk"],
                 "- 合计: %s" % report["totals"], "",
                 "| Flow | 状态 | PASS | FAIL | BLOCKED |",
                 "|---|---|---|---|---|"]
        for flow in report["flows"]:
            c = flow.get("counts", {})
            lines.append("| %s %s | %s | %s | %s | %s |"
                         % (flow["id"], flow["title"], flow["status"],
                            c.get("PASS", 0), c.get("FAIL", 0),
                            c.get("BLOCKED", 0)))
        lines += ["", "## 步骤明细", "",
                  "| Flow | 步骤 | 状态 | 说明 | 证据 |",
                  "|---|---|---|---|---|"]
        for flow in report["flows"]:
            for step in flow["steps"]:
                lines.append("| %s | %s | %s | %s | %s |"
                             % (flow["id"], step["title"], step["status"],
                                (step["detail"] or "").replace("|", "\\|")[:300],
                                "<br>".join(step["evidence"])))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# self-test (no device)
# ---------------------------------------------------------------------------
def self_test() -> int:
    failures = 0

    def expect(cond, msg):
        nonlocal failures
        if not cond:
            print("FAIL: " + msg)
            failures += 1

    content, questions = load_sample_tables()
    expect(len(content) == 28 and len(questions) == 3, "样例表 28×3")
    expect(content[26][2].count("\n") == 8, "第 27 行 8 个换行")
    expect(content[0][0].startswith("现在,需要"), "第 1 行 A 列是说明文字")
    # page indicator parsing
    for text, want in (("第 1 / 28 题", (1, 28)), ("第27/28题", (27, 28)),
                       ("第 3 / 3 题", (3, 3))):
        m = PAGE_INDICATOR_RE.search(text)
        expect(m is not None and (int(m.group(1)), int(m.group(2))) == want,
               "页码解析 %r -> %r" % (text, want))
    # question state / grid cell parsing
    m = QUESTION_STATE_RE.search("小题2 答案:未答")
    expect(m is not None and m.group(1) == "2" and STATE_VALUE[m.group(2)] is None,
           "小题状态解析")
    m = QUESTION_STATE_RE.search("小题10 答案：是")
    expect(m is not None and m.group(1) == "10", "全角冒号/两位数解析")
    expect(GRID_CELL_RE.search("第27题 答了未答完").group(2) == "答了未答完",
           "题号格状态解析")
    # colour classification
    for status in ("COMPLETE", "PARTIAL", "NONE"):
        best, distances, margin = classify_status_colour(STATUS_FILL[status])
        expect(best == status, "颜色分类 %s -> %s" % (status, best))
    expect(classify_status_colour((250, 250, 250))[0] in ("COMPLETE", "PARTIAL",
                                                          "NONE"),
           "近白色分类不崩溃")
    # expected export oracle for all-null answers must match gen_expected output
    null_answers = [[None] * len(questions) for _ in content]
    data = ge.build_export(content, questions, null_answers)
    expect(len(data) == 646, "全空答案导出应为 646 字节，实际 %d" % len(data))
    expect(data == ge.build_export(content, questions, null_answers), "oracle 稳定")
    # answer tracking defaults
    answers = [[None] * len(questions) for _ in content]
    expect(answers[0][0] is None and len(answers) == 28, "答案矩阵默认值")
    # csv writer used for synthetic data
    tmp = tempfile.mkdtemp(prefix="e2e-selftest-")
    path = write_csv(os.path.join(tmp, "t.csv"),
                     [["a", "b,c"], ["x", ""]])
    with open(path, "rb") as fh:
        raw = fh.read()
    expect(raw == b"a,\"b,c\"\r\nx,\r\n", "合成 CSV 写出格式: %r" % raw)
    # png_size on a generated PNG
    png_path = os.path.join(tmp, "t.png")
    with open(png_path, "wb") as fh:
        fh.write(wb._make_png(3, 2, 3, bytes([10] * 18), 0))
    expect(png_size(png_path) == (3, 2), "PNG 尺寸读取")

    # --- v1.1：翻译/导入已标注相关纯函数 ---
    expect(Runner.count_none([[1, None], [None, 2]]) == 2,
           "count_none 计数")
    expect(Runner.count_none([[1, 0], [1, 1]]) == 0, "count_none 无未答")
    expect(CJK_RE.search("本地翻译") is not None, "CJK 正则命中中文")
    expect(CJK_RE.search("hello") is None, "CJK 正则不命中英文")
    expect(LATIN_RE.search("中 → 英 hello") is not None, "拉丁字母正则")
    expect(len(EN_CONTENT_2ROWS) == 2
           and all(len(row) == 3 for row in EN_CONTENT_2ROWS),
           "英文合成内容为 2 行×3 列")
    # --- v2.0：NMT fixture 辅助函数 ---
    for text in ("p1", "p1\n\np2", "p1\n\np2\n\np3",
                 "p1\n\np2\n\np3\n\np4\n\np5"):
        cards = split_text_to_cards(text)
        expect(len(cards) == 3, "split_text_to_cards 应返回 3 张卡片")
        rebuilt = "\n\n".join(p for p in cards if p.strip() != "")
        expect(rebuilt == text, "split_text_to_cards 应可重建输入: %r" % text)

    tmp_nmt = tempfile.mkdtemp(prefix="nmt-selftest-")
    with open(os.path.join(tmp_nmt, "a.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "cases": [
            {"id": "s1", "direction": "zh_en", "input": "输入一",
             "translated": "out one", "translate_seconds": 1.5}]},
            fh, ensure_ascii=False)
    with open(os.path.join(tmp_nmt, "b.json"), "w", encoding="utf-8") as fh:
        json.dump([{"input": "输入二", "output": "out two",
                    "direction": "en_zh"}], fh, ensure_ascii=False)
    nmt_cases = load_nmt_expected_cases(tmp_nmt)
    expect(len(nmt_cases) == 2, "NMT fixture 应加载 2 条，实际 %d" % len(nmt_cases))
    expect(find_nmt_expected(nmt_cases, "输入一", "zh_en") is not None,
           "NMT fixture 按输入精确匹配")
    expect(find_nmt_expected(nmt_cases, "不存在", None) is None,
           "NMT fixture 未命中应返回 None")
    expect((find_nmt_expected(nmt_cases, "输入二", "en_zh") or {}).get("output")
           == "out two", "NMT fixture 方向匹配/输出字段解析")
    expect(nmt_direction_matches("zh_en", "zh_en")
           and not nmt_direction_matches("zh_en", "en_zh"),
           "direction 匹配判断")

    if failures:
        print("e2e_driver self-test: FAIL (%d)" % failures)
        return 1
    # --- v2.0：相似度/字符占比（Lead 更新的验收口径） ---
    expect(text_similarity("abc", "abc") == 1.0, "相似度：完全相同 = 1.0")
    expect(0.5 <= text_similarity("abcd", "abxd") < 1.0,
           "相似度：部分相同应在 (0.5,1)")
    expect(text_similarity("", "") == 1.0, "相似度：双空 = 1.0")
    expect(text_similarity("abc", "") == 0.0, "相似度：一空 = 0")
    expect(abs(char_class_ratio("abc123", LATIN_RE) - 0.5) < 1e-9,
           "拉丁字母占比 abc123 = 0.5")
    expect(char_class_ratio("", CJK_RE) == 0.0, "空串 CJK 占比 = 0")
    expect(char_class_ratio("中文中文abc", CJK_RE) > 0.5,
           "CJK 占比 中文中文abc > 0.5")

    if failures:
        print("e2e_driver self-test: FAIL (%d)" % failures)
        return 1
    print("e2e_driver self-test: PASS (样例表/oracle/页码/状态/颜色/CSV/PNG/"
          "v1.1 翻译与导入辅助函数/v2.0 NMT fixture/相似度)")
    return 0


def EXPECTED_STATUS_NAME(status: str) -> str:
    return STATUS_CN.get(status, status)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
ALL_FLOWS = ["apk", "primary", "dynamic", "invalid", "translate",
             "import_annotated", "translate_nmt"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Annotation APP E2E driver (adb)")
    ap.add_argument("--serial", help="adb 设备序列号（多设备时指定）")
    ap.add_argument("--apk", help="APK 路径（传给 verify_apk.py 做交付检查）")
    ap.add_argument("--apk-sha256", default=None,
                    help="断言被测/交付 APK 的 sha256（可选，供报告记录最终交付物）")
    ap.add_argument("--flows", default=",".join(ALL_FLOWS),
                    help="逗号分隔的 flow：%s（默认全部）" % ",".join(ALL_FLOWS))
    ap.add_argument("--self-test", action="store_true", help="无设备自测")
    ap.add_argument("--json", default=os.path.join(ARTIFACTS, "e2e_results.json"),
                    help="结果 JSON 路径")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    flows = [f.strip() for f in args.flows.split(",") if f.strip()]
    for f in flows:
        if f not in ALL_FLOWS:
            ap.error("未知 flow %r（可选：%s）" % (f, ",".join(ALL_FLOWS)))

    try:
        runner = Runner(serial=args.serial, apk=args.apk, json_path=args.json,
                        apk_sha256=args.apk_sha256)
    except SetupError as exc:
        print("SETUP ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        report = runner.run(flows)
    except SetupError as exc:
        print("SETUP ERROR: %s" % exc, file=sys.stderr)
        return 2
    except Exception:
        traceback.print_exc()
        return 2

    totals = report["totals"]
    print("\n==== E2E 汇总 ====")
    for flow in report["flows"]:
        print("  %-8s %-6s %s" % (flow["id"], flow["status"], flow.get("counts")))
    print("  合计: %s" % totals)
    ok = report["pass"]
    print("结论: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
