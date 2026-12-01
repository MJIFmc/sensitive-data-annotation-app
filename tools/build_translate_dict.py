#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成离线翻译词典资产（CC-CEDICT → gzip TSV）。

用法（在仓库任意目录均可运行；脚本用自身位置定位工程根目录）：

    python3 tools/build_translate_dict.py                 # 生成 assets/translate 下三个文件
    python3 tools/build_translate_dict.py --check         # 重新生成并与现有 assets 逐字节比对
    python3 tools/build_translate_dict.py --self-test     # 解析/确定性/样例查询自检（不写文件）
    python3 tools/build_translate_dict.py --input PATH    # 指定 CC-CEDICT 原始 txt
    python3 tools/build_translate_dict.py --download      # 输入缺失时从 GitHub 镜像下载
    python3 tools/build_translate_dict.py --out DIR       # 覆盖输出目录（默认 assets/translate）

输出（app/src/main/assets/translate/）：
    zh_en.tsv.gz   简体词条 <TAB> 英文释义（前 1~3 义项，"; " 连接；按词条升序）
    en_zh.tsv.gz   英文小写词条 <TAB> 中文释义（≤3 义项，"；" 连接；按词条升序）
    NOTICE.txt     CC-CEDICT 来源 / CC BY-SA 4.0 许可 / 生成工具与日期 / 两表条目数

确定性：同一输入字节 → 同一输出字节（gzip 头 mtime=0、不写文件名；排序/去重规则固定；
NOTICE 的生成日期取自输入文件 mtime 的 UTC 日期，因此 --check 可逐字节复核）。

仅使用 Python 标准库。原始词典（约 10MB）只用于重建资产，不打包进 APK。
"""

from __future__ import annotations

import argparse
import datetime
import gzip
import io
import os
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parent.parent          # annotation-app/
DEFAULT_INPUT = PROJECT_ROOT / "tools" / "dict-src" / "cedict_raw.txt"
DEFAULT_OUT_DIR = PROJECT_ROOT / "app" / "src" / "main" / "assets" / "translate"

DOWNLOAD_RAW_URL = (
    "https://raw.githubusercontent.com/rhcarvalho/cedict/main/"
    "cedict_1_0_ts_utf-8_mdbg.txt"
)
DOWNLOAD_TARBALL_URL = "https://codeload.github.com/rhcarvalho/cedict/tar.gz/refs/heads/main"
TARBALL_MEMBER_SUFFIX = "cedict_1_0_ts_utf-8_mdbg.txt"

MAX_GZ_TOTAL_BYTES = 8 * 1024 * 1024   # SPEC v1.1-R16：两个 gz 合计 ≤ 8MB
MAX_KEEP_DEFS = 3                     # zh_en：前 1~3 条英文短义
MAX_KEEP_SENSES = 3                   # en_zh：最多 3 个中文义项
MAX_EN_PHRASE_WORDS = 3               # en_zh 词条：1~3 词短语

# 格式：traditional simplified [pinyin] /def1/def2/.../
CEDICT_LINE_RE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/\s*$")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
KEY_STRIP_CHARS = " \t\"'“”‘’.,!?;:"


# --------------------------------------------------------------------------- #
# CC-CEDICT 解析
# --------------------------------------------------------------------------- #

def parse_cedict(text: str) -> dict[str, list[str]]:
    """解析 CC-CEDICT 文本 → {简体词条: [释义, ...]}（保持文件内出现顺序，词条/释义去重）。

    - 注释行（# 开头）、空行、无法匹配的坏行直接跳过（不抛异常）。
    - 只保留简体列含 CJK 汉字的词条（排除 "110"/"3Q" 之类非中文词条）。
    - 释义里形如 "CL:個|个[ge4]" 的量词标注跳过（对直译无意义）。
    - 释义内部空白折叠为单个空格，保证 TSV 单行。
    """
    zh_defs: dict[str, list[str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip("\r")
        if not line or line.startswith("#"):
            continue
        match = CEDICT_LINE_RE.match(line)
        if match is None:
            continue
        _traditional, simplified, _pinyin, defs_blob = match.groups()
        if not CJK_RE.search(simplified):
            continue
        defs = zh_defs.get(simplified)
        if defs is None:
            defs = []
            zh_defs[simplified] = defs
        for raw_def in defs_blob.split("/"):
            definition = " ".join(raw_def.split())
            if not definition or definition.startswith("CL:"):
                continue
            if definition not in defs:
                defs.append(definition)
    return zh_defs


def strip_to_prefix(text: str) -> str:
    """去掉英文释义开头的 "to " 前缀（不区分大小写）。"""
    if text[:3].lower() == "to ":
        return text[3:].strip()
    return text


def def_parts(raw_def: str) -> list[str]:
    """把一条释义拆成若干语义片段：去 "to " 前缀后按 ';' 拆分，并清理首尾标点。"""
    normalized = " ".join(strip_to_prefix(" ".join(raw_def.split())).split())
    parts: list[str] = []
    for piece in normalized.split(";"):
        piece = strip_to_prefix(piece.strip()).strip(KEY_STRIP_CHARS)
        if piece:
            parts.append(piece)
    return parts


# --------------------------------------------------------------------------- #
# 词表构建（确定性）
# --------------------------------------------------------------------------- #

def build_zh_en(zh_defs: dict[str, list[str]]) -> list[str]:
    """简体词条 → 英文释义；每个词条取前 1~3 条短义，'; ' 连接；按词条升序。"""
    lines: list[str] = []
    for word in sorted(zh_defs):
        definitions = zh_defs[word][:MAX_KEEP_DEFS]
        if not definitions:
            continue
        lines.append(word + "\t" + "; ".join(definitions))
    return lines


def _length_rank(word: str) -> int:
    """中文词条长度偏好：2~4 字最自然，单字次之，超长最后。"""
    length = len(word)
    if 2 <= length <= 4:
        return 0
    if length == 1:
        return 1
    return 2


def build_en_zh(zh_defs: dict[str, list[str]]) -> list[str]:
    """英文小写词条 → 中文释义（CC-CEDICT 英文 def 反向索引；按词条升序）。

    排序规则（确定性）：
      1. 语义优先级 tier：0=该词条首义且只有这一个义项；
         1=首义的首片段；2=后续义项整条；3=后续义项首片段；4=其余片段。
      2. 词条长度偏好（2~4 字 > 单字 > 更长）。
      3. 首次出现顺序（按简体词条升序确定）。
    每个英文词条最多保留 3 个中文义项。
    """
    sense_tier: dict[str, dict[str, int]] = {}
    sense_order: dict[str, dict[str, int]] = {}
    appearance = 0

    for word in sorted(zh_defs):
        defs = zh_defs[word]
        for def_index, raw_def in enumerate(defs):
            parts = def_parts(raw_def)
            if not parts:
                continue
            lowered = [part.lower() for part in parts]
            for part_index, part in enumerate(parts):
                if CJK_RE.search(part):
                    continue
                if not (1 <= len(part.split()) <= MAX_EN_PHRASE_WORDS):
                    continue
                key = part.lower()
                if def_index == 0:
                    if len(parts) == 1 and lowered[0] == key:
                        tier = 0
                    elif part_index == 0:
                        tier = 1
                    else:
                        tier = 3
                else:
                    if len(parts) == 1 and lowered[0] == key:
                        tier = 2
                    elif part_index == 0:
                        tier = 3
                    else:
                        tier = 4

                tiers = sense_tier.get(key)
                if tiers is None:
                    tiers = {}
                    sense_tier[key] = tiers
                    sense_order[key] = {}
                if word not in tiers:
                    tiers[word] = tier
                    sense_order[key][word] = appearance
                    appearance += 1
                elif tier < tiers[word]:
                    tiers[word] = tier

    lines: list[str] = []
    for key in sorted(sense_tier):
        tiers = sense_tier[key]
        order = sense_order[key]
        words = sorted(
            tiers,
            key=lambda w: (tiers[w], _length_rank(w), order[w]),
        )[:MAX_KEEP_SENSES]
        lines.append(key + "\t" + "；".join(words))
    return lines


def payload_bytes(lines: list[str]) -> bytes:
    """TSV 载荷：UTF-8、LF 换行、末尾换行。"""
    return ("\n".join(lines) + "\n").encode("utf-8")


def gzip_bytes(data: bytes) -> bytes:
    """确定性 gzip 压缩：mtime=0、不写文件名、级别 9（同一输入字节稳定）。"""
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, compresslevel=9, mtime=0) as gz:
        gz.write(data)
    return buffer.getvalue()


def input_date(input_path: Path) -> str:
    """NOTICE 生成日期：输入文件 mtime 的 UTC 日期（保证 --check 字节稳定）。"""
    stamp = os.stat(input_path).st_mtime
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime("%Y-%m-%d")


def format_mb(size: int) -> str:
    return "%.2f MB" % (size / (1024.0 * 1024.0))


NOTICE_TEMPLATE = """CC-CEDICT 离线翻译词表 NOTICE
================================

本应用（敏感数据标注）内置离线中英/英中词典，由 CC-CEDICT 衍生压缩词表构成。
App 内“翻译”功能的数据来源与许可声明如下。

来源（Source）
--------------
CC-CEDICT — Community maintained free Chinese-English dictionary, published by MDBG
  https://www.mdbg.net/chinese/dictionary?page=cc-cedict

镜像（Mirror used）
-------------------
  https://github.com/rhcarvalho/cedict
  cedict_1_0_ts_utf-8_mdbg.txt；镜像仓库代码许可 Apache-2.0，
  Copyright 2022 Rodolfo Carvalho。

许可（License）
---------------
Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)
  https://creativecommons.org/licenses/by-sa/4.0/
  Copyright (c) CC-CEDICT contributors / MDBG

  app/src/main/assets/translate/*.tsv.gz 为 CC-CEDICT 的衍生压缩词表，
  继续受 CC BY-SA 4.0 约束；再分发本应用或词表时须保留本声明并同样以
  CC BY-SA 4.0 共享词表部分。

词表与生成信息
--------------
格式：gzip 压缩 UTF-8 TSV（每行“词条<TAB>释义”，按词条升序、确定性生成）
  zh_en.tsv.gz  简体词条 → 英文释义（前 1~3 义项，"; " 连接）
  en_zh.tsv.gz  英文小写词条 → 中文释义（≤3 义项，"；" 连接）

生成工具：tools/build_translate_dict.py（仅 Python 标准库，可重复生成）
生成日期：{date}（取自输入文件 mtime 的 UTC 日期，保证 --check 逐字节稳定）
输入文件：tools/dict-src/cedict_raw.txt（约 10MB，仅开发期重建词表用，不打包进 APK）

条目数：
  zh_en.tsv.gz：{zh_count} 条（{zh_size}）
  en_zh.tsv.gz：{en_count} 条（{en_size}）
  两个 gz 合计：{total_size}
"""


def build_assets(input_path: Path) -> dict[str, bytes]:
    """构建全部资产（文件名 → 字节），不写磁盘。"""
    try:
        text = input_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:  # 明确提示，避免生成半截资产
        raise SystemExit("输入文件不是有效的 UTF-8 文本：%s（%s）" % (input_path, exc))

    zh_defs = parse_cedict(text)
    if not zh_defs:
        raise SystemExit("输入文件解析后没有任何有效词条：%s" % input_path)

    zh_lines = build_zh_en(zh_defs)
    en_lines = build_en_zh(zh_defs)
    zh_gz = gzip_bytes(payload_bytes(zh_lines))
    en_gz = gzip_bytes(payload_bytes(en_lines))
    notice = NOTICE_TEMPLATE.format(
        date=input_date(input_path),
        zh_count=len(zh_lines),
        en_count=len(en_lines),
        zh_size=format_mb(len(zh_gz)),
        en_size=format_mb(len(en_gz)),
        total_size=format_mb(len(zh_gz) + len(en_gz)),
    )
    return {
        "zh_en.tsv.gz": zh_gz,
        "en_zh.tsv.gz": en_gz,
        "NOTICE.txt": notice.encode("utf-8"),
    }


def build_stats(input_path: Path) -> tuple[dict[str, bytes], int, int]:
    assets = build_assets(input_path)
    zh_lines = gzip.decompress(assets["zh_en.tsv.gz"]).count(b"\n")
    en_lines = gzip.decompress(assets["en_zh.tsv.gz"]).count(b"\n")
    return assets, zh_lines, en_lines


# --------------------------------------------------------------------------- #
# 下载（输入缺失时）
# --------------------------------------------------------------------------- #

def _download_url(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "datannotation-build-translate-dict/1.0 (+offline-dictionary-build)",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def download_input(target: Path) -> None:
    """从 GitHub 镜像下载 CC-CEDICT 原始 txt（raw 失败则回退 codeload tarball）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    try:
        print("下载：%s" % DOWNLOAD_RAW_URL)
        data = _download_url(DOWNLOAD_RAW_URL)
        if _looks_like_cedict(data):
            _atomic_write(target, data)
            print("已下载原始词典：%s（%d 字节）" % (target, len(data)))
            return
        errors.append("raw 内容不是 CC-CEDICT 文本（%d 字节）" % len(data))
    except Exception as exc:  # noqa: BLE001 - 需要回退到 codeload，任何异常都记录
        errors.append("raw 下载失败：%s" % exc)

    try:
        print("回退下载：%s" % DOWNLOAD_TARBALL_URL)
        tar_bytes = _download_url(DOWNLOAD_TARBALL_URL, timeout=120)
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as archive:
            member = None
            for candidate in archive.getmembers():
                if candidate.isfile() and candidate.name.endswith(TARBALL_MEMBER_SUFFIX):
                    member = candidate
                    break
            if member is None:
                raise RuntimeError("tarball 内未找到 %s" % TARBALL_MEMBER_SUFFIX)
            extracted = archive.extractfile(member)
            if extracted is None:
                raise RuntimeError("tarball 成员读取失败：%s" % member.name)
            data = extracted.read()
        if not _looks_like_cedict(data):
            raise RuntimeError("下载内容不是 CC-CEDICT 文本")
        _atomic_write(target, data)
        print("已下载原始词典：%s（%d 字节）" % (target, len(data)))
        return
    except Exception as exc:  # noqa: BLE001
        errors.append("codeload 下载失败：%s" % exc)

    raise SystemExit(
        "无法获取 CC-CEDICT 原始词典。\n  - %s\n请手动下载后放到：%s"
        % ("\n  - ".join(errors), target)
    )


def _looks_like_cedict(data: bytes) -> bool:
    if len(data) < 1024:
        return False
    try:
        head = data[:4096].decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return False
    return head.startswith("# CC-CEDICT") or "[pinyin]" in head or "[" in head


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- #
# 生成 / 校验 / 自检
# --------------------------------------------------------------------------- #

def run_generate(input_path: Path, out_dir: Path) -> int:
    assets, zh_count, en_count = build_stats(input_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("zh_en.tsv.gz", "en_zh.tsv.gz", "NOTICE.txt"):
        _atomic_write(out_dir / name, assets[name])
        print("  写入 %-14s %10d 字节" % (name, len(assets[name])))
    total = len(assets["zh_en.tsv.gz"]) + len(assets["en_zh.tsv.gz"])
    print("")
    print("生成完成（输入：%s）" % input_path)
    print("  zh_en.tsv.gz : %6d 条  %s" % (zh_count, format_mb(len(assets["zh_en.tsv.gz"]))))
    print("  en_zh.tsv.gz : %6d 条  %s" % (en_count, format_mb(len(assets["en_zh.tsv.gz"]))))
    print("  两个 gz 合计 : %s（目标 ≤ %s）" % (format_mb(total), format_mb(MAX_GZ_TOTAL_BYTES)))
    if total > MAX_GZ_TOTAL_BYTES:
        print("错误：两个 gz 合计超过 %s 目标" % format_mb(MAX_GZ_TOTAL_BYTES), file=sys.stderr)
        return 1
    if not (out_dir / "NOTICE.txt").is_file():
        print("错误：NOTICE.txt 未生成", file=sys.stderr)
        return 1
    return 0


def _first_diff_offset(expected: bytes, actual: bytes) -> int:
    limit = min(len(expected), len(actual))
    for index in range(limit):
        if expected[index] != actual[index]:
            return index
    return limit


def run_check(input_path: Path, out_dir: Path) -> int:
    if not input_path.is_file():
        print("错误：输入文件不存在，无法重新生成校验：%s" % input_path, file=sys.stderr)
        return 1
    assets = build_assets(input_path)
    ok = True
    print("逐字节校验 %s" % out_dir)
    for name in ("zh_en.tsv.gz", "en_zh.tsv.gz", "NOTICE.txt"):
        expected = assets[name]
        path = out_dir / name
        if not path.is_file():
            print("  MISSING  %s（期望 %d 字节）" % (name, len(expected)))
            ok = False
            continue
        actual = path.read_bytes()
        if actual == expected:
            print("  OK       %s（%d 字节）" % (name, len(expected)))
        else:
            offset = _first_diff_offset(expected, actual)
            print(
                "  MISMATCH %s（现有 %d 字节 / 期望 %d 字节，首个差异偏移 %d）"
                % (name, len(actual), len(expected), offset)
            )
            ok = False
    if ok:
        print("--check 通过：现有资产与按当前输入重新生成的结果完全一致。")
    else:
        print("--check 失败：资产已漂移，请重新运行生成脚本。", file=sys.stderr)
    return 0 if ok else 1


SELF_TEST_SAMPLE = """\
# CC-CEDICT（自检用样本）
#! entries=6
中國 中国 [Zhong1 guo2] /China/
你好 你好 [ni3 hao3] /hello; hi/
世界 世界 [shi4 jie4] /world/
跑 跑 [pao3] /to run/to jog/
糟糕 糟糕 [zao1 gao1] /terrible/awful/
電腦 电脑 [dian4 nao3] /computer/PC/
這是一行無法解析的壞行
"""


class _SelfTest:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        if condition:
            self.passed += 1
        else:
            self.failed += 1
            print("FAIL: %s%s" % (name, ("  <<< " + detail) if detail else ""))

    def summary(self) -> int:
        print("")
        if self.failed:
            print("SELF-TEST FAILED：%d 项通过，%d 项失败" % (self.passed, self.failed))
            return 1
        print("SELF-TEST PASSED：%d 项检查全部通过" % self.passed)
        return 0


def run_self_test(input_path: Path, out_dir: Path) -> int:
    test = _SelfTest()
    print("== 1. CC-CEDICT 解析 ==")
    zh_defs = parse_cedict(SELF_TEST_SAMPLE)
    test.check("样本解析 6 条词条", len(zh_defs) == 6, "实际 %d" % len(zh_defs))
    test.check("忽略注释/坏行", "這是一行無法解析的壞行" not in zh_defs)
    test.check("释义去重保序", zh_defs.get("你好") == ["hello; hi"], str(zh_defs.get("你好")))
    test.check("多义项解析", zh_defs.get("糟糕") == ["terrible", "awful"], str(zh_defs.get("糟糕")))
    test.check("to 前缀保留在 zh_en 原文中", zh_defs.get("跑") == ["to run", "to jog"])

    print("== 2. zh_en 构建 ==")
    zh_lines = build_zh_en(zh_defs)
    zh_map = dict(line.split("\t", 1) for line in zh_lines)
    test.check("zh_en 条目数", len(zh_lines) == 6, "实际 %d" % len(zh_lines))
    test.check("中国 → China", zh_map.get("中国") == "China", str(zh_map.get("中国")))
    test.check("你好 → hello; hi", zh_map.get("你好") == "hello; hi", str(zh_map.get("你好")))
    test.check("跑 → to run; to jog", zh_map.get("跑") == "to run; to jog", str(zh_map.get("跑")))
    test.check("按词条升序", zh_lines == sorted(zh_lines), "未排序")
    test.check("最多 3 条释义", all(line.count("; ") <= 2 + 0 for line in zh_lines))

    print("== 3. en_zh 构建 ==")
    en_lines = build_en_zh(zh_defs)
    en_map = dict(line.split("\t", 1) for line in en_lines)
    test.check("hello → 你好", en_map.get("hello") == "你好", str(en_map.get("hello")))
    test.check("hi → 你好", en_map.get("hi") == "你好", str(en_map.get("hi")))
    test.check("china → 中国", en_map.get("china") == "中国", str(en_map.get("china")))
    test.check("world → 世界", en_map.get("world") == "世界", str(en_map.get("world")))
    test.check("run → 跑（去 to 前缀）", en_map.get("run") == "跑", str(en_map.get("run")))
    test.check("jog → 跑", en_map.get("jog") == "跑", str(en_map.get("jog")))
    test.check("pc → 电脑", en_map.get("pc") == "电脑", str(en_map.get("pc")))
    test.check("en_zh 按词条升序", en_lines == sorted(en_lines), "未排序")

    print("== 4. 确定性 / gzip 稳定性 ==")
    payload = payload_bytes(zh_lines)
    first = gzip_bytes(payload)
    second = gzip_bytes(payload)
    test.check("同输入两次 gzip 字节一致", first == second)
    test.check("gzip 头 mtime=0", first[4:8] == b"\x00\x00\x00\x00", repr(first[4:8]))
    test.check("gzip 可解压回原载荷", gzip.decompress(first) == payload)
    again = build_zh_en(parse_cedict(SELF_TEST_SAMPLE))
    test.check("重复构建 zh_en 一致", again == zh_lines)

    print("== 5. 真实词典（若存在） ==")
    if not input_path.is_file():
        print("  （跳过：输入文件不存在 %s，可用 --download 获取）" % input_path)
        test.check("输入文件存在性（跳过）", True)
    else:
        assets, zh_count, en_count = build_stats(input_path)
        test.check("zh_en 条目数 > 100000", zh_count > 100000, "实际 %d" % zh_count)
        test.check("en_zh 条目数 > 50000", en_count > 50000, "实际 %d" % en_count)
        total = len(assets["zh_en.tsv.gz"]) + len(assets["en_zh.tsv.gz"])
        test.check("两个 gz 合计 ≤ 8MB", total <= MAX_GZ_TOTAL_BYTES, format_mb(total))
        real_zh = dict(
            line.split("\t", 1)
            for line in gzip.decompress(assets["zh_en.tsv.gz"]).decode("utf-8").splitlines()
        )
        real_en = dict(
            line.split("\t", 1)
            for line in gzip.decompress(assets["en_zh.tsv.gz"]).decode("utf-8").splitlines()
        )
        test.check("样例查询：中国 → China", "China" in real_zh.get("中国", ""), real_zh.get("中国", ""))
        test.check("样例查询：你好 → hello", "hello" in real_zh.get("你好", ""), real_zh.get("你好", ""))
        test.check("样例查询：hello → 你好", "你好" in real_en.get("hello", ""), real_en.get("hello", ""))
        test.check("样例查询：good morning → 早上好", "早上好" in real_en.get("good morning", ""),
                   real_en.get("good morning", ""))
        test.check("样例查询：data → 数据", "数据" in real_en.get("data", ""), real_en.get("data", ""))

    print("== 6. 现有资产与 NOTICE 一致性（若存在） ==")
    asset_names = ("zh_en.tsv.gz", "en_zh.tsv.gz", "NOTICE.txt")
    if not input_path.is_file() or not all((out_dir / name).is_file() for name in asset_names):
        print("  （跳过：输入文件或 assets 尚未生成；生成后可运行 --check 复核）")
        test.check("资产一致性（跳过）", True)
    else:
        assets, zh_count, en_count = build_stats(input_path)
        ok_counts = True
        for name, expected_count in (("zh_en.tsv.gz", zh_count), ("en_zh.tsv.gz", en_count)):
            path = out_dir / name
            if not path.is_file():
                ok_counts = False
                print("  MISSING %s" % path)
                continue
            actual_count = gzip.decompress(path.read_bytes()).count(b"\n")
            if actual_count != expected_count:
                ok_counts = False
                print("  %s 行数 %d != 期望 %d" % (name, actual_count, expected_count))
        test.check("现有资产行数与重建一致", ok_counts)
        notice_path = out_dir / "NOTICE.txt"
        if notice_path.is_file():
            notice = notice_path.read_text(encoding="utf-8")
            test.check("NOTICE 含两表条目数", str(zh_count) in notice and str(en_count) in notice)
        else:
            test.check("NOTICE.txt 存在", False, "缺失 %s" % notice_path)

    return test.summary()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="生成离线翻译词典资产（CC-CEDICT → gzip TSV，确定性、可重复）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                        help="CC-CEDICT 原始 txt（默认 tools/dict-src/cedict_raw.txt）")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR,
                        help="输出目录（默认 app/src/main/assets/translate）")
    parser.add_argument("--download", action="store_true",
                        help="输入文件缺失时从 GitHub 镜像下载")
    parser.add_argument("--check", action="store_true",
                        help="重新生成后与现有 assets 逐字节比对（不写文件）")
    parser.add_argument("--self-test", action="store_true",
                        help="运行解析/确定性/样例查询自检（不写文件）")
    args = parser.parse_args(argv)

    input_path: Path = args.input.resolve()
    out_dir: Path = args.out.resolve()

    if args.self_test:
        if not input_path.is_file() and args.download is False:
            print("提示：输入文件不存在，--self-test 将跳过真实词典检查：%s" % input_path)
        if args.download and not input_path.is_file():
            download_input(input_path)
        return run_self_test(input_path, out_dir)

    if not input_path.is_file():
        if args.download:
            download_input(input_path)
        else:
            print(
                "错误：输入文件不存在：%s\n"
                "  - 请放到该路径，或运行：python3 tools/build_translate_dict.py --download\n"
                "  - 也可用 --input 指定其他路径" % input_path,
                file=sys.stderr,
            )
            return 2

    if args.check:
        return run_check(input_path, out_dir)
    return run_generate(input_path, out_dir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
