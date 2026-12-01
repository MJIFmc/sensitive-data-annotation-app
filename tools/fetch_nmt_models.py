#!/usr/bin/env python3
"""下载离线 NMT（opus-mt int8 ONNX）模型到 assets 并校验 SHA256。

ONNX 模型合计约 216MB，不纳入 Git 仓库；首次构建前运行本脚本获取。
模型来源/许可：Helsinki-NLP/opus-mt-*（ONNX 量化版本由 Xenova 转换发布），
详见 THIRD_PARTY_LICENSES.md 与 assets/translate/NMT-NOTICE.txt。

用法：
  python3 tools/fetch_nmt_models.py            # 下载缺失文件并校验
  python3 tools/fetch_nmt_models.py --check    # 只校验已有文件
  python3 tools/fetch_nmt_models.py --force    # 重新下载
"""
import argparse
import hashlib
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "app/src/main/assets/translate/nmt"

# tokenizer.json（65001 词表 Unigram，用于生成 vocab.bin）单独下载到 tools/nmt-src/
TOKENIZERS = [
    ("zh_en", "b306d0301cf280bfd647d7067b5ade2a97b987e6d678df110703c002433643ff"),
    ("en_zh", "d0c7da27056e8f42adce9e76d8e792e5daa64e15f5acd2e7aabf0121877dd4c1"),
]
TOK_DIR = ROOT / "tools/nmt-src"

# (方向, 文件名, 远端路径, sha256)
FILES = [
    ("zh_en", "encoder.onnx", "onnx/encoder_model_quantized.onnx",
     "84d5e171b626bc8b6b220d022ac58696e9528c25deeacca62b5cbf4364547a99"),
    ("zh_en", "decoder.onnx", "onnx/decoder_model_merged_quantized.onnx",
     "c6b7f04ff1ba0fbd1bf6852599b4c0cad6fe512d57cd887f44ef36cf705424cb"),
    ("en_zh", "encoder.onnx", "onnx/encoder_model_quantized.onnx",
     "d3b7912bf6a9bd27e4c074c2df91d4ff3d5b4bc5f7f6c8d7cc9c805c98fbafee"),
    ("en_zh", "decoder.onnx", "onnx/decoder_model_merged_quantized.onnx",
     "023be4f841f4c47cd65fffcbaa81c0d99d7f7e0138f7ba0e03fa220a4e688aff"),
]
REPOS = {
    "zh_en": "Xenova/opus-mt-zh-en",
    "en_zh": "Xenova/opus-mt-en-zh",
}
MIRRORS = [
    "https://hf-mirror.com/{repo}/resolve/main/{path}",
    "https://huggingface.co/{repo}/resolve/main/{path}",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"下载 {url}")
    with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            buf = r.read(1 << 20)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            if total:
                print(f"\r  {done/1048576:.1f}/{total/1048576:.1f} MiB", end="", flush=True)
    print()
    os.replace(tmp, dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="只校验，不下载")
    ap.add_argument("--force", action="store_true", help="强制重新下载")
    args = ap.parse_args()

    ok = True
    for direction, expected in TOKENIZERS:
        dest = TOK_DIR / direction / "tokenizer.json"
        if not args.force and dest.exists() and sha256_file(dest) == expected:
            print(f"[OK] {dest.relative_to(ROOT)}  ({dest.stat().st_size} B)")
            continue
        if args.check:
            print(f"[MISS] {dest.relative_to(ROOT)}")
            ok = False
            continue
        last_err = None
        for tpl in MIRRORS:
            url = tpl.format(repo=REPOS[direction], path="tokenizer.json")
            try:
                download(url, dest)
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                print(f"  失败：{e}")
        if not dest.exists():
            print(f"[FAIL] 无法下载 {dest}：{last_err}")
            ok = False
            continue
        got = sha256_file(dest)
        if got != expected:
            print(f"[FAIL] SHA256 不匹配 {dest}\n  期望 {expected}\n  实际 {got}")
            ok = False
        else:
            print(f"[OK] {dest.relative_to(ROOT)}  ({dest.stat().st_size} B)")

    for direction, name, rel, expected in FILES:
        dest = DEST / direction / name
        if not args.force and dest.exists() and sha256_file(dest) == expected:
            print(f"[OK] {dest.relative_to(ROOT)}  ({dest.stat().st_size} B)")
            continue
        if args.check:
            print(f"[MISS] {dest.relative_to(ROOT)}")
            ok = False
            continue
        last_err = None
        for tpl in MIRRORS:
            url = tpl.format(repo=REPOS[direction], path=rel)
            try:
                download(url, dest)
                break
            except Exception as e:  # noqa: BLE001 - 尝试下一个镜像
                last_err = e
                print(f"  失败：{e}")
        if not dest.exists():
            print(f"[FAIL] 无法下载 {dest}：{last_err}")
            ok = False
            continue
        got = sha256_file(dest)
        if got != expected:
            print(f"[FAIL] SHA256 不匹配 {dest}\n  期望 {expected}\n  实际 {got}")
            ok = False
        else:
            print(f"[OK] {dest.relative_to(ROOT)}  ({dest.stat().st_size} B)")

    if ok:
        print("\n模型与 tokenizer 就绪。下一步：python3 tools/build_nmt_assets.py（生成 vocab.bin/NOTICE）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
