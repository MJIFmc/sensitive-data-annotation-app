#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线神经翻译（opus-mt int8 ONNX）参考实现 —— 与 App 的 Java 实现逐规则一致。

用途：
  1. 生成 E2E 期望译文 `tools/nmt-fixtures/expected/v2_expected.json`；
  2. 生成合成英文测试数据 `tools/nmt-fixtures/synthetic/`（供 E2E 导入）；
  3. 快速验证模型/分词质量（`--text`）。

规则（与 Java NmtVocab / TextSegmenter / NmtTranslator 契约一致，SPEC v2.0-R18）：
  - 分词：tokenizer.json（normalizer=null；model.unk_id 修正为 1）→ 与 Java 逐 id 一致；
    Java 端由 tools/nmt-fixtures/tokenizer_cases.json 逐 id 验证。
  - 分段：splitParagraphs（'\\n'，去 '\\r'，trim，丢空段）→ splitSentences
    （按 。！？!?；; . 切分并保留标点+收尾引号/括号；单句 >300 code point 时在
    前 300 内最后一个软断点 ，,、 处切，否则硬切）→ 逐句贪心解码 →
    joinSentences（zh→en 单空格；en→zh 直接拼接）→ 段落之间用单个 '\\n' 连接。
  - 解码：编码器 input_ids/attention_mask 全 1；合并解码器首步 past 全零长
    [1,8,0,64] + use_cache_branch=false；后续 past decoder 用上一步 present，
    past encoder 固定用第 1 步 present（pinned）；贪心 argmax；no-repeat-3-gram
    （序列含 decoder_start，屏蔽会重复的三元组后继）；遇 eos(0) 停止；
    maxNewTokens = min(256, max(16, srcTokens*3+8))，srcTokens = len(encode(sentence)) 含 eos。
  - 解码字符串：跳过 0/1/65000，'▁'→空格，trim（与 Java NmtVocab.decode 相同）。

运行环境（需要 onnxruntime + tokenizers）：
  # 生成 E2E 期望译文必须用 onnxruntime==1.20.0（与 APK 内置 onnxruntime-android:1.20.0 一致）；
  # 不同 ORT 版本的 int8 kernel/图优化数值差异会改变 greedy 输出，导致 E2E 逐字不一致。
  python3 tools/nmt_reference.py --expected
  # 快速翻译可用任意 ORT 版本（仅提示不一致风险，不影响 App 契约）：
  python3 tools/nmt_reference.py --text "你好" --direction zh_en
  可选 `--models-dir`：默认使用 APK assets（app/src/main/assets/translate/nmt）；
  也兼容 <已下载的模型目录>（encoder_model_quantized.onnx / decoder_model_merged_quantized.onnx）。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path

# 与 APK 内置 onnxruntime-android 版本一致；生成 expected 时必须严格匹配
REQUIRED_ONNXRUNTIME_VERSION = "1.20.0"

SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parent.parent
SOURCE_DIR = PROJECT_ROOT / "tools" / "nmt-src"
DEFAULT_MODELS_DIR = PROJECT_ROOT / "app" / "src" / "main" / "assets" / "translate" / "nmt"
FIXTURES_DIR = PROJECT_ROOT / "tools" / "nmt-fixtures"
FIXTURES_EXPECTED_DIR = FIXTURES_DIR / "expected"
FIXTURES_SYNTHETIC_DIR = FIXTURES_DIR / "synthetic"
CONTENT_SAMPLE = PROJECT_ROOT / "tools" / "testdata" / "content_input_sample.csv"

DIRECTIONS = ("zh_en", "en_zh")
DIRECTION_ALIASES = {
    "zh_en": ("zh_en", "zh-en", "zh_en_XX"),
    "en_zh": ("en_zh", "en-zh", "en_XX"),
}

# ---- 与 Java 完全一致的常量/规则 ----
EOS_ID = 0
UNK_ID = 1
PAD_ID = 65000
DECODER_START_ID = 65000
NUM_LAYERS = 6
NUM_HEADS = 8
HEAD_DIM = 64
MAX_NEW_TOKENS = 256
MIN_NEW_TOKENS = 16
NO_REPEAT_NGRAM = 3
TOKENIZER_UNK_FIX_ID = 1

WHITESPACE_CODE_POINTS = frozenset(
    list(range(0x09, 0x0E))
    + [0x20, 0x85, 0xA0, 0x1680]
    + list(range(0x2000, 0x200B))
    + [0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
)
SENTENCE_ENDINGS = "。！？!?；;."
CLOSERS = "\"'”’)】》」』"
SOFT_BREAKS = "，,、"
MAX_UNIT_CODE_POINTS = 300


# --------------------------------------------------------------------------- #
# 文本分段（与 Java TextSegmenter 逐行对齐）
# --------------------------------------------------------------------------- #

def _strip_ws(text: str) -> str:
    start = 0
    end = len(text)
    while start < end and ord(text[start]) in WHITESPACE_CODE_POINTS:
        start += 1
    while end > start and ord(text[end - 1]) in WHITESPACE_CODE_POINTS:
        end -= 1
    return text[start:end]


def split_paragraphs(text: str) -> list[str]:
    paragraphs: list[str] = []
    if not text:
        return paragraphs
    start = 0
    for index, char in enumerate(text):
        if char == "\n":
            paragraph = text[start:index]
            if paragraph.endswith("\r"):
                paragraph = paragraph[:-1]
            paragraph = _strip_ws(paragraph)
            if paragraph:
                paragraphs.append(paragraph)
            start = index + 1
    paragraph = text[start:]
    if paragraph.endswith("\r"):
        paragraph = paragraph[:-1]
    paragraph = _strip_ws(paragraph)
    if paragraph:
        paragraphs.append(paragraph)
    return paragraphs


def _add_unit(units: list[str], raw_unit: str) -> None:
    unit = _strip_ws(raw_unit)
    if not unit:
        return
    if len(unit) <= MAX_UNIT_CODE_POINTS:
        units.append(unit)
        return
    units.extend(_split_long_unit(unit))


def _split_long_unit(unit: str) -> list[str]:
    pieces: list[str] = []
    total = len(unit)
    start = 0
    while start < total:
        end = min(total, start + MAX_UNIT_CODE_POINTS)
        cut = end
        # 在 [start+1, end] 内找最后一个软断点（至少保留 1 个字符）
        for index in range(end, start, -1):
            if unit[index - 1] in SOFT_BREAKS:
                cut = index
                break
        piece = _strip_ws(unit[start:cut])
        if piece:
            pieces.append(piece)
        start = cut
    return pieces


def split_sentences(paragraph: str) -> list[str]:
    units: list[str] = []
    if not paragraph:
        return units
    length = len(paragraph)
    start = 0
    index = 0
    while index < length:
        char = paragraph[index]
        if char not in SENTENCE_ENDINGS:
            index += 1
            continue
        end = index + 1
        while end < length:
            nxt = paragraph[end]
            if nxt in SENTENCE_ENDINGS or nxt in CLOSERS:
                end += 1
            else:
                break
        _add_unit(units, paragraph[start:end])
        start = end
        index = end
    if start < length:
        _add_unit(units, paragraph[start:])
    return units


def join_sentences(sentences: list[str], zh_to_en: bool) -> str:
    if not sentences:
        return ""
    if zh_to_en:
        return " ".join(sentence for sentence in sentences if sentence)
    return "".join(sentence for sentence in sentences if sentence)


# --------------------------------------------------------------------------- #
# 分词（tokenizers 加载 + 纯 Python 镜像自检）
# --------------------------------------------------------------------------- #

class TokenizerMirror:
    """纯 Python Unigram 镜像（与 Java NmtVocab 同规则），用于交叉验证 tokenizers。"""

    def __init__(self, tokenizer_json: Path):
        data = json.loads(tokenizer_json.read_text(encoding="utf-8"))
        vocab = data["model"]["vocab"]
        self.pieces = [piece for piece, _ in vocab]
        self.scores = [score for _, score in vocab]
        self.min_score = min(self.scores)
        self.unk_score = self.min_score - 10.0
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

    def _metaspace_segments(self, word: str) -> list[str]:
        segments: list[str] = []
        if not word:
            return segments
        if word.startswith("▁"):
            return self._split_marks(word, 0)
        first = word.find("▁")
        if first < 0:
            return ["▁" + word]
        segments.append("▁" + word[:first])
        segments.extend(self._split_marks(word, first))
        return segments

    @staticmethod
    def _split_marks(text: str, start: int) -> list[str]:
        segments: list[str] = []
        current = start
        for index in range(start + 1, len(text)):
            if text[index] == "▁":
                segments.append(text[current:index])
                current = index
        segments.append(text[current:])
        return segments

    def _encode_segment(self, segment: str, out: list[int]) -> None:
        code_points = [ord(char) for char in segment]
        size = len(code_points)
        if size == 0:
            return
        best = [float("-inf")] * (size + 1)
        best[0] = 0.0
        back: list[tuple[int, int] | None] = [None] * (size + 1)
        for start in range(size):
            if best[start] == float("-inf"):
                continue
            node = 0
            cursor = start
            found = False
            while cursor < size:
                node = self._children[node].get(code_points[cursor])
                if node is None:
                    break
                cursor += 1
                token = self._token[node]
                if token is not None:
                    found = True
                    candidate = best[start] + token[1]
                    if candidate > best[cursor]:
                        best[cursor] = candidate
                        back[cursor] = (start, token[0])
            if not found:
                candidate = best[start] + self.unk_score
                if candidate > best[start + 1]:
                    best[start + 1] = candidate
                    back[start + 1] = (start, UNK_ID)
        if best[size] == float("-inf"):
            out.extend([UNK_ID] * size)
            return
        reversed_ids: list[int] = []
        position = size
        while position > 0:
            previous, piece_id = back[position]
            reversed_ids.append(piece_id)
            position = previous
        out.extend(reversed(reversed_ids))

    def encode(self, text: str) -> list[int]:
        out: list[int] = []
        word: list[str] = []
        for char in text:
            if ord(char) in WHITESPACE_CODE_POINTS:
                if word:
                    for segment in self._metaspace_segments("".join(word)):
                        self._encode_segment(segment, out)
                    word = []
            else:
                word.append(char)
        if word:
            for segment in self._metaspace_segments("".join(word)):
                self._encode_segment(segment, out)
        out.append(EOS_ID)
        return out

    def decode(self, ids: list[int]) -> str:
        text = "".join(
            self.pieces[piece_id]
            for piece_id in ids
            if piece_id not in (EOS_ID, UNK_ID, PAD_ID) and 0 <= piece_id < len(self.pieces)
        )
        return _strip_ws(text.replace("▁", " "))


def load_tokenizer(direction: str):
    from tokenizers import Tokenizer  # noqa: PLC0415

    path = SOURCE_DIR / direction / "tokenizer.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["normalizer"] = None
    raw["model"]["unk_id"] = TOKENIZER_UNK_FIX_ID
    return Tokenizer.from_str(json.dumps(raw))


# --------------------------------------------------------------------------- #
# 模型推理
# --------------------------------------------------------------------------- #

def _onnxruntime_version() -> str:
    import onnxruntime as ort  # noqa: PLC0415

    return ort.__version__


def require_expected_onnxruntime() -> None:
    """生成 E2E 期望译文前强制校验 ORT 版本（APK 内置 1.20.0）。"""
    version = _onnxruntime_version()
    if version != REQUIRED_ONNXRUNTIME_VERSION:
        raise SystemExit(
            "生成 expected 必须使用 onnxruntime==%s（与 APK 内置 onnxruntime-android 一致），"
            "当前为 %s。\n不同 ORT 版本的 int8 数值差异会改变 greedy 输出，导致 E2E 逐字不一致。\n"
            "建议：python3 tools/nmt_reference.py --expected"
            % (REQUIRED_ONNXRUNTIME_VERSION, version)
        )


class NmtModel:
    def __init__(self, models_dir: Path, direction: str, threads: int):
        import onnxruntime as ort  # noqa: PLC0415

        version = ort.__version__
        if version != REQUIRED_ONNXRUNTIME_VERSION:
            print(
                "警告：当前 onnxruntime %s 与 APK 内置 %s 不一致，输出可能与 App 不同（生成 expected 时会被拒绝）。"
                % (version, REQUIRED_ONNXRUNTIME_VERSION)
            )
        self.direction = direction
        self.tokenizer = load_tokenizer(direction)
        self.mirror = TokenizerMirror(SOURCE_DIR / direction / "tokenizer.json")
        encoder_path, decoder_path = _find_model_files(models_dir, direction)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.encoder = ort.InferenceSession(
            str(encoder_path), options, providers=["CPUExecutionProvider"]
        )
        self.decoder = ort.InferenceSession(
            str(decoder_path), options, providers=["CPUExecutionProvider"]
        )
        self.decoder_input_names = [item.name for item in self.decoder.get_inputs()]
        self.present_names = [
            output.name for output in self.decoder.get_outputs() if output.name.startswith("present.")
        ]
        self.zero_past = {
            name: _zeros((1, NUM_HEADS, 0, HEAD_DIM))
            for name in self.decoder_input_names
            if name.startswith("past_key_values.")
        }

    @property
    def zh_to_en(self) -> bool:
        return self.direction == "zh_en"

    def encode(self, text: str) -> list[int]:
        return list(self.tokenizer.encode(text).ids)

    def decode(self, ids: list[int]) -> str:
        return self.mirror.decode(ids)

    def translate_sentence(self, sentence: str) -> tuple[str, dict]:
        import numpy as np  # noqa: PLC0415

        source_ids = self.encode(sentence)
        if self.mirror.encode(sentence) != source_ids:
            raise SystemExit(
                "分词镜像与 tokenizers 不一致，reference 不可信：%r\n mirror=%r\n tokenizers=%r"
                % (sentence, self.mirror.encode(sentence), source_ids)
            )
        source = np.array([source_ids], dtype=np.int64)
        attention_mask = np.ones_like(source)
        encoder_outputs = self.encoder.run(
            None, {"input_ids": source, "attention_mask": attention_mask}
        )
        hidden = encoder_outputs[0]
        source_length = hidden.shape[1]
        max_new_tokens = min(MAX_NEW_TOKENS, max(MIN_NEW_TOKENS, len(source_ids) * 3 + 8))

        past = self.zero_past
        pinned_encoder_past: dict[str, object] = {}
        sequence = [DECODER_START_ID]
        current = np.array([[DECODER_START_ID]], dtype=np.int64)
        use_cache = False
        steps = 0
        started = time.perf_counter()
        for _ in range(max_new_tokens):
            feeds = {
                "encoder_attention_mask": attention_mask,
                "input_ids": current,
                "encoder_hidden_states": hidden,
                "use_cache_branch": np.array([use_cache], dtype=bool),
            }
            feeds.update(past)
            outputs = self.decoder.run(None, feeds)
            logits = outputs[0][0, -1].astype(np.float32).copy()
            # no-repeat-3-gram 屏蔽（序列含 decoder_start；与 HF NoRepeatNGramLogitsProcessor 同规则）
            if len(sequence) >= NO_REPEAT_NGRAM:
                prefix = tuple(sequence[-(NO_REPEAT_NGRAM - 1):])
                for index in range(len(sequence) - NO_REPEAT_NGRAM + 1):
                    if tuple(sequence[index:index + NO_REPEAT_NGRAM - 1]) == prefix:
                        logits[sequence[index + NO_REPEAT_NGRAM - 1]] = -math.inf
            next_token = int(np.argmax(logits))
            steps += 1
            if next_token == EOS_ID:
                break
            sequence.append(next_token)
            new_past: dict[str, object] = {}
            for output_index, output_name in enumerate(self.present_names):
                new_past[output_name.replace("present.", "past_key_values.")] = outputs[output_index + 1]
            if not pinned_encoder_past:
                pinned_encoder_past = {
                    key: value for key, value in new_past.items() if ".encoder." in key
                }
            # past encoder 固定第 1 步 present（pinned），decoder 用上一步 present
            for key, value in pinned_encoder_past.items():
                new_past[key] = value
            past = new_past
            current = np.array([[next_token]], dtype=np.int64)
            use_cache = True
        elapsed = time.perf_counter() - started
        decoded = self.decode(sequence[1:])
        python_decoded = self.tokenizer.decode(sequence[1:])
        if decoded != python_decoded:
            raise SystemExit(
                "decode 镜像与 tokenizers 不一致：%r\n mirror=%r\n tokenizers=%r"
                % (sentence, decoded, python_decoded)
            )
        meta = {
            "src_tokens": len(source_ids),
            "out_tokens": steps,
            "encoder_length": int(source_length),
            "seconds": elapsed,
        }
        return decoded, meta

    def translate(self, text: str) -> tuple[str, dict]:
        paragraphs = split_paragraphs(text)
        translated_paragraphs: list[str] = []
        total_sentences = 0
        for paragraph in paragraphs:
            total_sentences += len(split_sentences(paragraph))
        done = 0
        seconds = 0.0
        out_tokens = 0
        for paragraph in paragraphs:
            sentences = split_sentences(paragraph)
            translated_sentences: list[str] = []
            for sentence in sentences:
                translated, meta = self.translate_sentence(sentence)
                translated_sentences.append(translated)
                done += 1
                seconds += meta["seconds"]
                out_tokens += meta["out_tokens"]
                print(
                    "    [%d/%d] %s ... -> %s (%.2fs)"
                    % (done, total_sentences, _shorten(sentence, 40), _shorten(translated, 60), meta["seconds"])
                )
            translated_paragraphs.append(join_sentences(translated_sentences, self.zh_to_en))
        translated = "\n".join(paragraph for paragraph in translated_paragraphs if paragraph)
        return translated, {
            "sentences": total_sentences,
            "decode_seconds": seconds,
            "out_tokens": out_tokens,
        }


def _zeros(shape: tuple[int, ...]):
    import numpy as np  # noqa: PLC0415

    return np.zeros(shape, dtype=np.float32)


def _shorten(text: str, limit: int) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _find_model_files(models_dir: Path, direction: str) -> tuple[Path, Path]:
    candidates: list[tuple[Path, Path]] = []
    for name in DIRECTION_ALIASES[direction]:
        directory = models_dir / name
        candidates.append((directory / "encoder.onnx", directory / "decoder.onnx"))
        candidates.append(
            (
                directory / "encoder_model_quantized.onnx",
                directory / "decoder_model_merged_quantized.onnx",
            )
        )
        candidates.append(
            (
                directory / "encoder_model.onnx",
                directory / "decoder_model_merged.onnx",
            )
        )
    for encoder, decoder in candidates:
        if encoder.is_file() and decoder.is_file():
            return encoder, decoder
    raise SystemExit(
        "未找到 %s 方向的 ONNX 模型（尝试目录 %s）" % (direction, models_dir)
    )


# --------------------------------------------------------------------------- #
# expected fixtures 生成
# --------------------------------------------------------------------------- #

def _read_content_rows() -> list[list[str]]:
    with CONTENT_SAMPLE.open(encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.reader(handle)]


def collect_page_text(rows: list[list[str]], index: int) -> str:
    """等价 App 的 collectPageText：seq + "\\n\\n" + title + "\\n\\n" + body。"""
    row = rows[index]
    return row[0] + "\n\n" + row[1] + "\n\n" + row[2]


SYNTHETIC_CONTENT = [
    ["EN-0001", "Hello world and offline translation",
     "This is a sample English content used for testing the offline neural machine translation feature. "
     "It is split into three cards: seq, title and body."],
    ["EN-0002", "Second English sample", "This second page exists only to make the imported table valid."],
]
SYNTHETIC_RULE = [["A", "Is this page readable?"]]


def write_synthetic_csvs() -> None:
    FIXTURES_SYNTHETIC_DIR.mkdir(parents=True, exist_ok=True)
    with (FIXTURES_SYNTHETIC_DIR / "content_en.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for row in SYNTHETIC_CONTENT:
            writer.writerow(row)
    with (FIXTURES_SYNTHETIC_DIR / "rule_2col.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(SYNTHETIC_RULE[0])


def generate_expected(models_dir: Path, threads: int) -> None:
    require_expected_onnxruntime()
    rows = _read_content_rows()
    # 1) 合成英文数据 CSV（E2E 导入用；第 1 页 3 段恰好是 seq/title/body）
    write_synthetic_csvs()
    synthetic_page1 = (
        SYNTHETIC_CONTENT[0][0] + "\n\n" + SYNTHETIC_CONTENT[0][1] + "\n\n" + SYNTHETIC_CONTENT[0][2]
    )

    cases = [
        ("sample_page1_zh_en", "zh_en", collect_page_text(rows, 0)),
        ("sample_page27_zh_en", "zh_en", collect_page_text(rows, 26)),
        ("synthetic_en_zh", "en_zh", synthetic_page1),
    ]

    FIXTURES_EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    models: dict[str, NmtModel] = {}
    for case_id, direction, text in cases:
        print("== %s (%s) ==" % (case_id, direction))
        if direction not in models:
            print("  加载模型（%s）..." % direction)
            load_start = time.perf_counter()
            models[direction] = NmtModel(models_dir, direction, threads)
            print("  模型加载耗时 %.2fs" % (time.perf_counter() - load_start))
        model = models[direction]
        started = time.perf_counter()
        translated, meta = model.translate(text)
        elapsed = time.perf_counter() - started
        print(
            "  完成：%d 句, %d 输出 token, 翻译耗时 %.2fs（解码 %.2fs）"
            % (meta["sentences"], meta["out_tokens"], elapsed, meta["decode_seconds"])
        )
        results.append(
            {
                "id": case_id,
                "direction": direction,
                "input": text,
                "translated": translated,
                "translate_seconds": round(elapsed, 2),
            }
        )
    payload = {"version": 1, "cases": results}
    target = FIXTURES_EXPECTED_DIR / "v2_expected.json"
    target.write_text(json.dumps(payload, ensure_ascii=True, indent=2) + "\n", encoding="ascii")
    print("")
    print("已写入 %s（%d cases，纯 ASCII）" % (target, len(results)))
    for case in results:
        print("  %-20s %-5s %.2fs  %d 字符" % (case["id"], case["direction"], case["translate_seconds"], len(case["translated"])))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="opus-mt int8 离线翻译参考实现（生成 fixtures / 快速验证）")
    parser.add_argument("--expected", action="store_true", help="生成 tools/nmt-fixtures/expected/v2_expected.json")
    parser.add_argument("--text", default=None, help="快速翻译一段文本")
    parser.add_argument("--direction", default=None, choices=list(DIRECTIONS), help="指定方向（--text 时可选，默认自动检测）")
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR, help="模型根目录（默认 APK assets/translate/nmt）")
    parser.add_argument("--threads", type=int, default=4, help="onnxruntime intra_op 线程数（默认 4）")
    args = parser.parse_args(argv)

    models_dir: Path = args.models_dir.resolve()
    threads = max(1, args.threads)

    if args.expected:
        generate_expected(models_dir, threads)
        return 0

    if args.text is not None:
        text = args.text
        direction = args.direction
        if direction is None:
            cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff" or "\u3400" <= char <= "\u4dbf")
            latin = sum(1 for char in text if char.isascii() and char.isalpha())
            direction = "zh_en" if cjk >= latin else "en_zh"
        model = NmtModel(models_dir, direction, threads)
        translated, meta = model.translate(text)
        print(translated)
        print("--- direction=%s sentences=%d tokens=%d decode=%.2fs ---"
              % (direction, meta["sentences"], meta["out_tokens"], meta["decode_seconds"]))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
