#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 v2.0 神经网络翻译的 vocabulary 资产与 fixtures。

核心职责（SPEC v2.0-R18）：
  1. 从 `tools/nmt-src/<dir>/tokenizer.json`（65001 词表 Unigram）生成
     `app/src/main/assets/translate/nmt/<dir>/vocab.bin`（小端二进制，确定性）；
  2. 生成 `app/src/main/assets/translate/NMT-NOTICE.txt`（来源/许可/ONNX sha256/tokenizer 说明）；
  3. `--check` 重新生成并与现有资产逐字节比对；
  4. `--fixtures` 生成 `tools/nmt-fixtures/`：
       - tokenizer_cases.json：字符串 → 两个方向的 Python tokenizers id 数组 + decode 结果
       - vocab/{zh_en,en_zh}.bin：vocab.bin 副本（供单测复制进 test resources）
       - README.md：文件用途与 Java/Python 契约说明

用法：
  python3 tools/build_nmt_assets.py                # 生成 vocab.bin + NMT-NOTICE.txt + fixtures/vocab 副本
  python3 tools/build_nmt_assets.py --check        # 逐字节校验（不写文件）
  python3 tools/build_nmt_assets.py --fixtures
                                                   # 追加生成 tokenizer_cases.json（需要 tokenizers 库）

依赖：vocab.bin / NOTICE / fixtures 副本只使用 Python 标准库；
      --fixtures 的 tokenizer_cases 需要 `tokenizers` 库（本机在 /tmp/nmt-venv）。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import sys
from pathlib import Path

# --------------------------------------------------------------------------- #
# 路径与常量
# --------------------------------------------------------------------------- #

SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parent.parent                     # annotation-app/
SOURCE_DIR = PROJECT_ROOT / "tools" / "nmt-src"
NMT_ASSET_DIR = PROJECT_ROOT / "app" / "src" / "main" / "assets" / "translate" / "nmt"
TRANSLATE_ASSET_DIR = PROJECT_ROOT / "app" / "src" / "main" / "assets" / "translate"
NOTICE_PATH = TRANSLATE_ASSET_DIR / "NMT-NOTICE.txt"
FIXTURES_DIR = PROJECT_ROOT / "tools" / "nmt-fixtures"
FIXTURES_VOCAB_DIR = FIXTURES_DIR / "vocab"
FIXTURES_EXPECTED_DIR = FIXTURES_DIR / "expected"
CONTENT_SAMPLE = PROJECT_ROOT / "tools" / "testdata" / "content_input_sample.csv"

DIRECTIONS = ("zh_en", "en_zh")

MAGIC = b"NMTV"
FORMAT_VERSION = 1
EOS_ID = 0
UNK_ID = 1
PAD_ID = 65000
DECODER_START_ID = 65000
NUM_LAYERS = 6
NUM_HEADS = 8
HEAD_DIM = 64
HIDDEN_SIZE = 512

VOCAB_SIZE = 65001

# tokenizer.json 的镜像转换瑕疵修正：JSON 里 model.unk_id=2（词表 id2 是 ","），
# 原样加载会把词表外字符（emoji/生僻字）编码成逗号 id；SPEC 要求 unk=1（词表 <unk>）。
# 生成 fixtures 与参考实现时统一把 model.unk_id 修正为 1，保证与 Java NmtVocab 一致。
TOKENIZER_UNK_FIX_ID = 1

# Unicode White_Space 属性（与 tokenizers 的 WhitespaceSplit / Rust char::is_whitespace 一致）
WHITESPACE_CODE_POINTS = frozenset(
    list(range(0x09, 0x0E))
    + [0x20, 0x85, 0xA0, 0x1680]
    + list(range(0x2000, 0x200B))
    + [0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
)

UNK_PENALTY = 10.0


# --------------------------------------------------------------------------- #
# vocab.bin 生成（纯标准库）
# --------------------------------------------------------------------------- #

def load_tokenizer_vocab(tokenizer_json: Path) -> list[tuple[str, float]]:
    with tokenizer_json.open(encoding="utf-8") as handle:
        data = json.load(handle)
    model = data.get("model") or {}
    vocab = model.get("vocab")
    if not isinstance(vocab, list) or len(vocab) != VOCAB_SIZE:
        raise SystemExit(
            "tokenizer.json 词表尺寸异常：%r（期望 %d）：%s"
            % (len(vocab) if isinstance(vocab, list) else None, VOCAB_SIZE, tokenizer_json)
        )
    result: list[tuple[str, float]] = []
    for index, item in enumerate(vocab):
        if not isinstance(item, list) or len(item) != 2:
            raise SystemExit("tokenizer.json 词表第 %d 项格式错误：%r" % (index, item))
        piece, score = item[0], item[1]
        if not isinstance(piece, str) or not isinstance(score, (int, float)):
            raise SystemExit("tokenizer.json 词表第 %d 项类型错误：%r" % (index, item))
        result.append((piece, float(score)))
    if result[EOS_ID][0] != "</s>" or result[UNK_ID][0] != "<unk>" or result[PAD_ID][0] != "<pad>":
        raise SystemExit("tokenizer.json 词表 id 0/1/65000 不是 </s>/<unk>/<pad>")
    return result


def build_vocab_bytes(vocab: list[tuple[str, float]]) -> bytes:
    """按 SPEC 格式序列化：magic + version + 10×int32 header + 65001×(byteLen,piece,score)。"""
    encoded = [piece.encode("utf-8") for piece, _ in vocab]
    max_piece_len = max(len(raw) for raw in encoded)
    out = bytearray()
    out += MAGIC
    out += struct.pack("<i", FORMAT_VERSION)
    out += struct.pack(
        "<10i",
        len(vocab),
        EOS_ID,
        UNK_ID,
        PAD_ID,
        DECODER_START_ID,
        NUM_LAYERS,
        NUM_HEADS,
        HEAD_DIM,
        HIDDEN_SIZE,
        max_piece_len,
    )
    for (piece, score), raw in zip(vocab, encoded):
        out += struct.pack("<i", len(raw))
        out += raw
        out += struct.pack("<f", score)
    return bytes(out)


# --------------------------------------------------------------------------- #
# NMT-NOTICE.txt 生成（确定性：无生成日期，sha256 来自资产文件）
# --------------------------------------------------------------------------- #

NOTICE_TEMPLATE = """离线神经网络翻译（NMT）模型 NOTICE
======================================

本应用（敏感数据标注）内置离线神经网络翻译模型，用于中英双向翻译。
推理完全在设备本地完成（onnxruntime-android），不联网、不申请任何权限。

## 模型来源与许可

| 方向 | 原始模型 | 许可 | ONNX 转换镜像 |
|---|---|---|---|
| 中 → 英 | Helsinki-NLP/opus-mt-zh-en | CC-BY-4.0 | Xenova/opus-mt-zh-en |
| 英 → 中 | Helsinki-NLP/opus-mt-en-zh | Apache-2.0 | Xenova/opus-mt-en-zh |

- 原始模型：Helsinki-NLP（MarianMT / OPUS-MT），见 https://huggingface.co/Helsinki-NLP
- ONNX 量化版本（int8，transformers.js 转换）：Xenova/opus-mt-*（镜像 hf-mirror.com）
- 推理运行库：onnxruntime-android（Microsoft，MIT License）
- 词表：由 `tools/nmt-src/<dir>/tokenizer.json`（65001 词表 Unigram，来自同一镜像）转换而来

## 内置资产与 SHA256

```
{asset_table}
```

- 每个方向包含 `encoder.onnx`（编码器）与 `decoder.onnx`（合并解码器，含 KV cache 分支）；
  APK 构建时通过 `noCompress ['onnx']` 以未压缩 asset 存放（避免构建期压缩、加快运行时读取；
  由 Java 读取 asset 字节后调用 createSession(byte[]) 创建 ORT session）。
- `vocab.bin` 由 `tools/build_nmt_assets.py` 从 tokenizer.json 确定性生成（小端二进制：
  magic "NMTV" + header + pieces/scores；`--check` 可逐字节复核），条数见下。
- tokenizer 说明：空白切分 + Metaspace（每词前加 "▁"）+ Unigram Viterbi；
  原始镜像 tokenizer.json 的 `model.unk_id` 已按词表 `<unk>` 的真实 id（1）修正，
  以符合本工程未覆盖字符使用 unk=1 的约定（样例文本不包含词表外字符，不影响翻译结果）。

## 词表条目数

{entry_table}

## 生成工具

`tools/build_nmt_assets.py`（Python 标准库；确定性、可重复生成；`--check` 逐字节校验）。
`tools/nmt_reference.py`（onnxruntime + tokenizers 参考实现，用于生成 E2E 期望译文）。
"""


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_notice(vocab_sizes: dict[str, int]) -> bytes:
    rows = []
    for direction in DIRECTIONS:
        for name in ("encoder.onnx", "decoder.onnx"):
            path = NMT_ASSET_DIR / direction / name
            if not path.is_file():
                raise SystemExit("缺少模型资产，无法生成 NOTICE：%s" % path)
            rows.append(
                "%s  %s  %d 字节"
                % (_sha256_of(path), "assets/translate/nmt/%s/%s" % (direction, name), path.stat().st_size)
            )
    entries = "\n".join(
        "- `assets/translate/nmt/%s/vocab.bin`：%d 条" % (direction, vocab_sizes[direction])
        for direction in DIRECTIONS
    )
    return NOTICE_TEMPLATE.format(
        asset_table="\n".join(rows),
        entry_table=entries,
    ).encode("utf-8")


# --------------------------------------------------------------------------- #
# 纯 Python tokenizer 镜像（与 Java NmtVocab 同规则；用于 fixtures 自检）
# --------------------------------------------------------------------------- #

class VocabIndex:
    """Unigram 词表 + trie（纯 Python，镜像 Java 实现）。"""

    def __init__(self, vocab: list[tuple[str, float]]):
        self.pieces = [piece for piece, _ in vocab]
        self.scores = [score for _, score in vocab]
        self.min_score = min(self.scores)
        self.unk_score = self.min_score - UNK_PENALTY
        # trie: children_cp_node, token_at_node=(piece_id, score)
        self._children: list[dict[int, int]] = [{}]
        self._token: list[tuple[int, float] | None] = [None]
        for piece_id, (piece, score) in enumerate(vocab):
            node = 0
            for char in piece:
                children = self._children[node]
                nxt = children.get(ord(char))
                if nxt is None:
                    nxt = len(self._children)
                    self._children.append({})
                    self._token.append(None)
                    children[ord(char)] = nxt
                node = nxt
            self._token[node] = (piece_id, score)


def _split_whitespace(text: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    for char in text:
        if ord(char) in WHITESPACE_CODE_POINTS:
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(char)
    if current:
        tokens.append("".join(current))
    return tokens


def _encode_pretoken(index: VocabIndex, pretoken: str, out: list[int]) -> None:
    code_points = [ord(char) for char in pretoken]
    size = len(code_points)
    if size == 0:
        return
    negative_inf = float("-inf")
    best = [negative_inf] * (size + 1)
    best[0] = 0.0
    back: list[tuple[int, int] | None] = [None] * (size + 1)
    for start in range(size):
        if best[start] == negative_inf:
            continue
        node = 0
        cursor = start
        found = False
        while cursor < size:
            node = index._children[node].get(code_points[cursor])
            if node is None:
                break
            cursor += 1
            token = index._token[node]
            if token is not None:
                found = True
                candidate = best[start] + token[1]
                if candidate > best[cursor]:
                    best[cursor] = candidate
                    back[cursor] = (start, token[0])
        if not found:
            candidate = best[start] + index.unk_score
            if candidate > best[start + 1]:
                best[start + 1] = candidate
                back[start + 1] = (start, UNK_ID)
    if best[size] == negative_inf:
        out.extend([UNK_ID] * size)
        return
    pieces_rev: list[int] = []
    position = size
    while position > 0:
        previous, piece_id = back[position]  # type: ignore[misc]
        pieces_rev.append(piece_id)
        position = previous
    pieces_rev.reverse()
    out.extend(pieces_rev)


def _metaspace_segments(pretoken: str) -> list[str]:
    """复刻 tokenizers Sequence[WhitespaceSplit, Metaspace(add_prefix_space, split=true)]。

    Metaspace 先把空格替换为 "▁"，再在每个 "▁" 处切分为新片段（该片段以 "▁" 开头）；
    若首个片段不以 "▁" 开头则补前缀 "▁"。WhitespaceSplit 已去掉所有 Unicode 空白。
    """
    segments: list[str] = []
    if not pretoken:
        return segments
    if pretoken.startswith("▁"):
        segments.extend(_split_on_metaspace_mark(pretoken))
        return segments
    first_mark = pretoken.find("▁")
    if first_mark < 0:
        segments.append("▁" + pretoken)
        return segments
    segments.append("▁" + pretoken[:first_mark])
    segments.extend(_split_on_metaspace_mark(pretoken[first_mark:]))
    return segments


def _split_on_metaspace_mark(text: str) -> list[str]:
    segments: list[str] = []
    start = 0
    for position, char in enumerate(text):
        if char == "▁" and position > start:
            segments.append(text[start:position])
            start = position
    if start < len(text):
        segments.append(text[start:])
    return segments


def mirror_encode(index: VocabIndex, text: str) -> list[int]:
    out: list[int] = []
    for pretoken in _split_whitespace(text):
        for segment in _metaspace_segments(pretoken):
            _encode_pretoken(index, segment, out)
    out.append(EOS_ID)
    return out


def mirror_decode(index: VocabIndex, ids: list[int]) -> str:
    builder: list[str] = []
    for piece_id in ids:
        if piece_id in (EOS_ID, UNK_ID, PAD_ID):
            continue
        if 0 <= piece_id < len(index.pieces):
            builder.append(index.pieces[piece_id])
    return "".join(builder).replace("▁", " ").strip()


# --------------------------------------------------------------------------- #
# fixtures 生成（需要 tokenizers 库）
# --------------------------------------------------------------------------- #

def _load_python_tokenizer(direction: str):
    """加载 tokenizer.json：normalizer 置 null（身份归一化）+ unk_id 修正为 1。"""
    try:
        from tokenizers import Tokenizer  # noqa: PLC0415 - 仅在 --fixtures 时依赖
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            "生成 tokenizer fixtures 需要 tokenizers 库；请用参考 venv 运行：\n"
            "  python3 tools/build_nmt_assets.py --fixtures\n"
            "（%s）" % exc
        )
    path = SOURCE_DIR / direction / "tokenizer.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["normalizer"] = None
    raw["model"]["unk_id"] = TOKENIZER_UNK_FIX_ID
    return Tokenizer.from_str(json.dumps(raw))


def _read_csv_rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.reader(handle)]


def _fixture_texts() -> list[str]:
    """fixtures 覆盖清单：样例长文/全角标点/中英混排/emoji/空白/空串等。"""
    rows = _read_csv_rows(CONTENT_SAMPLE)
    page1 = rows[0]
    page27 = rows[26]
    texts: list[str] = []
    # 样例内容表第 1 行 seq/title/body（注意 seq 本身是说明性长文）
    texts.extend(page1)
    # 第 27 行长正文（374 字、8 个换行）
    texts.append(page27[2])
    # 整页 collectPageText（供 E2E 样例）
    texts.append(page1[0] + "\n\n" + page1[1] + "\n\n" + page1[2])
    texts.append("NO-1027\n\nTITLE-1027\n\n" + page27[2])
    # 英文句子（en→zh 方向）
    texts.append("This is a sample English sentence for offline translation.")
    texts.append("Hello, world!")
    texts.append("I'm a student. It's a nice day. Let's go for a walk in the park.")
    # 中英混排
    texts.append("中英混排 mix 测试 ABC123，还有标点！")
    texts.append("现在,需要为敏感数据标注写一个竖屏的安卓APP标注程序")
    # 全角标点
    texts.append("你好，世界！这是一个全角标点测试：包括（括号）、顿号、分号；以及问号？")
    # emoji / 词表外字符（触发 unk=1）
    texts.append("你好😀世界🚀测试")
    texts.append("emoji 😀 test")
    # 空白串
    texts.append("")
    texts.append("   ")
    texts.append("  多个   空格\t制表\n换行  ")
    texts.append("a\u00a0b\u3000c\u2028d")       # NBSP / 全角空格 / 行分隔符
    # 字面 ▁ 与特殊样字符
    texts.append("▁literal▁piece")
    texts.append("长句测试：" + "这是一个用于测试超长句子的中文片段，" * 20 + "结束。")
    # 去重（保序）
    unique: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if text not in seen:
            seen.add(text)
            unique.append(text)
    return unique


def write_tokenizer_cases() -> int:
    zh_en = _load_python_tokenizer("zh_en")
    en_zh = _load_python_tokenizer("en_zh")
    zh_index = VocabIndex(load_tokenizer_vocab(SOURCE_DIR / "zh_en" / "tokenizer.json"))
    en_index = VocabIndex(load_tokenizer_vocab(SOURCE_DIR / "en_zh" / "tokenizer.json"))

    cases = []
    mismatches = []
    for text in _fixture_texts():
        ids_zh = list(zh_en.encode(text).ids)
        ids_en = list(en_zh.encode(text).ids)
        decoded_zh = zh_en.decode(ids_zh)
        decoded_en = en_zh.decode(ids_en)
        cases.append(
            {
                "text": text,
                "ids_zh_en": ids_zh,
                "ids_en_zh": ids_en,
                "decoded_zh_en": decoded_zh,
                "decoded_en_zh": decoded_en,
            }
        )
        # 纯 Python 镜像自检：必须与 tokenizers 完全一致（Java 实现按同一规则）
        if mirror_encode(zh_index, text) != ids_zh:
            mismatches.append(("zh_en", text, mirror_encode(zh_index, text), ids_zh))
        if mirror_encode(en_index, text) != ids_en:
            mismatches.append(("en_zh", text, mirror_encode(en_index, text), ids_en))
        if mirror_decode(zh_index, ids_zh) != decoded_zh:
            mismatches.append(("decode_zh_en", text, mirror_decode(zh_index, ids_zh), decoded_zh))
        if mirror_decode(en_index, ids_en) != decoded_en:
            mismatches.append(("decode_en_zh", text, mirror_decode(en_index, ids_en), decoded_en))

    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "cases": cases}
    (FIXTURES_DIR / "tokenizer_cases.json").write_text(
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=False) + "\n",
        encoding="ascii",
    )
    if mismatches:
        for kind, text, mirror, expected in mismatches[:10]:
            print("MISMATCH [%s] %r\n  mirror=%r\n  python=%r" % (kind, text, mirror, expected))
        raise SystemExit("纯 Python 镜像与 tokenizers 不一致：%d 处" % len(mismatches))
    print("tokenizer_cases.json：%d 条 case，纯 Python 镜像与 tokenizers 完全一致" % len(cases))
    return len(cases)


def write_vocab_copies() -> None:
    FIXTURES_VOCAB_DIR.mkdir(parents=True, exist_ok=True)
    for direction in DIRECTIONS:
        source = NMT_ASSET_DIR / direction / "vocab.bin"
        if not source.is_file():
            raise SystemExit("缺少 vocab.bin，请先运行默认生成：%s" % source)
        (FIXTURES_VOCAB_DIR / (direction + ".bin")).write_bytes(source.read_bytes())


def write_fixtures_readme() -> None:
    readme = """# NMT fixtures (v2.0)

Generated by `tools/build_nmt_assets.py`; do not edit by hand.

## Files

- `tokenizer_cases.json` - tokenizer parity fixtures. For every case:
  - `text`: input string (JSON-escaped; the file is pure ASCII)
  - `ids_zh_en` / `ids_en_zh`: token ids produced by Python `tokenizers` for the
    `zh_en` / `en_zh` tokenizer (`normalizer=null`, `model.unk_id` fixed to 1,
    appended eos id 0 at the end)
  - `decoded_zh_en` / `decoded_en_zh`: Python tokenizer decode of those ids
  Java `NmtVocab.encode` must return exactly the same id array, and
  `NmtVocab.decode` must return exactly the decoded string.
  Note: the upstream tokenizer.json has `model.unk_id=2` (a conversion artifact;
  vocabulary id 2 is ","), which would encode out-of-vocabulary characters as a
  comma id. Both the fixtures and the reference implementation pin `unk_id` to 1
  (the real `<unk>` id), matching the SPEC requirement unk=1 and Java NmtVocab.

- `vocab/zh_en.bin`, `vocab/en_zh.bin` - byte copies of the packaged
  `assets/translate/nmt/<direction>/vocab.bin`; copy them into unit-test
  resources if tests cannot read the assets directory.

- `expected/v2_expected.json` - reference translation outputs (generated by
  `tools/nmt_reference.py`). See that file / tools/nmt_reference.py docstring.
  IMPORTANT: regenerate it with **onnxruntime==1.20.0** (same version as the
  APK's onnxruntime-android:1.20.0). Different ORT versions differ numerically
  in int8 kernels and can change greedy outputs, which would break E2E
  exact-text comparison; the reference script refuses `--expected` otherwise.
  Command: `python3 tools/nmt_reference.py --expected`
  Observed evidence (ORT 1.20.0 vs 1.32.0, same ids): encoder hidden states
  differ by ~1e-5; at one greedy step the top1-top2 logit margin changed from
  ~0.155 to ~0.0067, flipping the chosen token and diverging the sentence.

## Translation segmentation contract (Java TextSegmenter == Python reference)

NmtTranslator.translate(text, direction):
1. `paragraphs = TextSegmenter.splitParagraphs(text)`
   split on '\\n' (trailing '\\r' removed), trim each paragraph, drop blank ones.
2. for each paragraph: `sentences = TextSegmenter.splitSentences(paragraph)`
   split after sentence-final punctuation (U+3002, U+FF01, U+FF1F, '!', '?',
   U+FF1B, ';', and ASCII '.'); punctuation is kept, together with immediately
   following closing quotes/brackets (ASCII '.' means English sentences split on
   periods too; decimals such as 1.5 will also split, which is accepted).
   Units longer than 300 code points are re-split at the last
   soft break (U+FF0C, ',', U+3001) within the first 300 code points, otherwise
   hard-cut at 300 code points.
3. translate each sentence independently (greedy, no-repeat-3, maxNewTokens =
   min(256, max(16, srcTokens*3+8)), srcTokens = len(encode(sentence)) including eos).
4. paragraph result = `TextSegmenter.joinSentences(translatedSentences, zhToEn)`
   (zhToEn: single space join; en->zh: direct concatenation).
5. final text = paragraphs joined with a single '\\n'.
"""

    (FIXTURES_DIR / "README.md").write_text(readme, encoding="ascii")


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #

def generate_assets() -> dict[str, bytes]:
    assets: dict[str, bytes] = {}
    vocab_sizes: dict[str, int] = {}
    for direction in DIRECTIONS:
        tokenizer_json = SOURCE_DIR / direction / "tokenizer.json"
        if not tokenizer_json.is_file():
            raise SystemExit("缺少 tokenizer.json：%s" % tokenizer_json)
        vocab = load_tokenizer_vocab(tokenizer_json)
        assets["%s/vocab.bin" % direction] = build_vocab_bytes(vocab)
        vocab_sizes[direction] = len(vocab)
    assets["NMT-NOTICE.txt"] = build_notice(vocab_sizes)
    return assets


def write_assets(assets: dict[str, bytes]) -> None:
    for name, data in assets.items():
        if name == "NMT-NOTICE.txt":
            target = NOTICE_PATH
        else:
            target = NMT_ASSET_DIR / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print("  写入 %-28s %9d 字节" % ("assets/translate/nmt/" + name if name != "NMT-NOTICE.txt" else "NMT-NOTICE.txt", len(data)))


def run_generate() -> int:
    assets = generate_assets()
    write_assets(assets)
    write_vocab_copies()
    print("")
    for direction in DIRECTIONS:
        data = assets["%s/vocab.bin" % direction]
        print(
            "  %s/vocab.bin : %d 条, %d 字节"
            % (direction, VOCAB_SIZE, len(data))
        )
    print("  NMT-NOTICE.txt : %d 字节" % len(assets["NMT-NOTICE.txt"]))
    print("  fixtures/vocab 副本已更新")
    return 0


def run_check() -> int:
    expected = generate_assets()
    ok = True
    print("逐字节校验 NMT 资产：")
    for name in sorted(expected):
        target = NOTICE_PATH if name == "NMT-NOTICE.txt" else NMT_ASSET_DIR / name
        if not target.is_file():
            print("  MISSING  %s（期望 %d 字节）" % (name, len(expected[name])))
            ok = False
            continue
        actual = target.read_bytes()
        if actual == expected[name]:
            print("  OK       %s（%d 字节）" % (name, len(actual)))
        else:
            print("  MISMATCH %s（现有 %d / 期望 %d）" % (name, len(actual), len(expected[name])))
            ok = False
    print("--check 通过：NMT 资产与重新生成结果一致。" if ok else "--check 失败：资产已漂移。")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="生成 NMT vocab.bin / NMT-NOTICE / fixtures")
    parser.add_argument("--check", action="store_true", help="重新生成并与现有资产逐字节比对（不写文件）")
    parser.add_argument("--fixtures", action="store_true", help="额外生成 tools/nmt-fixtures/tokenizer_cases.json（需 tokenizers）")
    args = parser.parse_args(argv)

    if args.check:
        return run_check()

    status = run_generate()
    if status != 0:
        return status

    if args.fixtures:
        count = write_tokenizer_cases()
        write_vocab_copies()
        write_fixtures_readme()
        print("fixtures 生成完成：%d 条 tokenizer case" % count)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
