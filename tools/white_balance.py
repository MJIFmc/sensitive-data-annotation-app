#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""White-balance check for APP screenshots (SPEC.md §7.9 / R11).

R11 requires that the *sum* of every R, G and B channel over the whole screen be
approximately 1:1:1 (so the UI does not look tinted and is not tiring).  This tool
decodes PNG screenshots and reports:

    sums      = (ΣR, ΣG, ΣB)
    shares    = (ΣR, ΣG, ΣB) / total          -> ideally (1/3, 1/3, 1/3)
    deviation = max over channels of |share - 1/3| / (1/3) * 100 %
    PASS      when deviation <= threshold (default 3.0 %)

PNG decoding uses the Python standard library only (zlib + PNG scanline filters,
8-bit RGB/RGBA/grey/grey-alpha, non-interlaced).  Pillow is used as an optional
fast path when it is installed; ``--backend stdlib`` forces the reference decoder
and ``--backend pil`` requires Pillow.  Both paths must give identical sums and
the ``--self-test`` mode checks that when Pillow is available.

Usage:
  python3 tools/white_balance.py docs/screenshots/*.png
  python3 tools/white_balance.py shot.png --threshold 3.0 --json out.json
  python3 tools/white_balance.py shot.png --crop 0,200,1080,2000   # drop bars
  python3 tools/white_balance.py --self-test

Exit codes: 0 all images PASS, 1 at least one FAIL, 2 error.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class ImageError(Exception):
    pass


# ---------------------------------------------------------------------------
# PNG decoding (reference implementation, stdlib only)
# ---------------------------------------------------------------------------
def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw: bytes, width: int, height: int, channels: int) -> bytes:
    """Undo PNG scanline filters; returns width*height*channels bytes (padded rows)."""
    stride = width * channels
    out = bytearray(stride * height)
    pos = 0
    for y in range(height):
        if pos >= len(raw):
            raise ImageError("PNG 数据截断：缺少第 %d 行" % (y + 1))
        ftype = raw[pos]
        pos += 1
        end = pos + stride
        if end > len(raw):
            raise ImageError("PNG 数据截断：第 %d 行不足" % (y + 1))
        line = raw[pos:end]
        pos = end
        row_start = y * stride
        prior_start = (y - 1) * stride
        if ftype == 0:  # None
            out[row_start:row_start + stride] = line
        elif ftype == 1:  # Sub
            cur = bytearray(line)
            for i in range(channels, stride):
                cur[i] = (cur[i] + cur[i - channels]) & 0xFF
            out[row_start:row_start + stride] = cur
        elif ftype == 2:  # Up
            cur = bytearray(line)
            if y > 0:
                for i in range(stride):
                    cur[i] = (cur[i] + out[prior_start + i]) & 0xFF
            out[row_start:row_start + stride] = cur
        elif ftype == 3:  # Average
            cur = bytearray(line)
            for i in range(stride):
                left = cur[i - channels] if i >= channels else 0
                up = out[prior_start + i] if y > 0 else 0
                cur[i] = (cur[i] + ((left + up) >> 1)) & 0xFF
            out[row_start:row_start + stride] = cur
        elif ftype == 4:  # Paeth
            cur = bytearray(line)
            for i in range(stride):
                left = cur[i - channels] if i >= channels else 0
                up = out[prior_start + i] if y > 0 else 0
                upleft = out[prior_start + i - channels] if (y > 0 and i >= channels) else 0
                cur[i] = (cur[i] + _paeth(left, up, upleft)) & 0xFF
            out[row_start:row_start + stride] = cur
        else:
            raise ImageError("不支持的 PNG 过滤器类型 %d（第 %d 行）" % (ftype, y + 1))
    return bytes(out)


def decode_png_stdlib(path: str):
    """Decode a PNG into (width, height, rgb_bytes). 8-bit, non-interlaced."""
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.startswith(PNG_SIGNATURE):
        raise ImageError("%s 不是 PNG 文件" % path)
    pos = len(PNG_SIGNATURE)
    width = height = None
    bit_depth = color_type = interlace = None
    idat = bytearray()
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        pos += 8
        payload = data[pos:pos + length]
        if len(payload) != length:
            raise ImageError("PNG 数据截断（chunk %r）" % ctype)
        pos += length + 4  # skip CRC
        if ctype == b"IHDR":
            (width, height, bit_depth, color_type,
             _compression, _filter, interlace) = struct.unpack(">IIBBBBB", payload)
        elif ctype == b"IDAT":
            idat.extend(payload)
        elif ctype == b"IEND":
            break
    if width is None or height is None:
        raise ImageError("PNG 缺少 IHDR")
    if bit_depth != 8:
        raise ImageError("仅支持 8-bit PNG，实际 %s-bit" % bit_depth)
    if interlace != 0:
        raise ImageError("不支持隔行扫描 PNG")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ImageError("不支持的 PNG 颜色类型 %s" % color_type)
    if color_type == 3:
        raise ImageError("不支持调色板 PNG（截图应为 RGB/RGBA）")
    raw = zlib.decompress(bytes(idat))
    pixels = _unfilter(raw, width, height, channels)
    # expand to RGB
    n = width * height
    rgb = bytearray(n * 3)
    if color_type == 2:
        rgb[:] = pixels
    elif color_type == 6:
        rgb[0::3] = pixels[0::4]
        rgb[1::3] = pixels[1::4]
        rgb[2::3] = pixels[2::4]
    elif color_type == 0:
        g = pixels
        rgb[0::3] = g
        rgb[1::3] = g
        rgb[2::3] = g
    elif color_type == 4:
        g = pixels[0::2]
        rgb[0::3] = g
        rgb[1::3] = g
        rgb[2::3] = g
    return width, height, bytes(rgb)


def decode_png_pil(path: str):
    from PIL import Image  # local import: optional dependency
    with Image.open(path) as img:
        img = img.convert("RGB")
        return img.width, img.height, img.tobytes()


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------
def analyse_rgb(width: int, height: int, rgb: bytes, crop=None) -> dict:
    if crop is not None:
        x, y, w, h = crop
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
            raise ImageError("裁剪区域 %r 超出图片 %dx%d" % (crop, width, height))
        row_bytes = width * 3
        out = bytearray()
        for row in range(y, y + h):
            start = row * row_bytes + x * 3
            out.extend(rgb[start:start + w * 3])
        rgb = bytes(out)
        width, height = w, h
    n = width * height
    r = sum(rgb[0::3])
    g = sum(rgb[1::3])
    b = sum(rgb[2::3])
    total = r + g + b
    if total == 0:
        raise ImageError("图片全黑（ΣRGB=0），无法计算白平衡")
    ideal = total / 3.0
    shares = [r / total, g / total, b / total]
    deviations = [abs(s * 3.0 - 1.0) * 100.0 for s in shares]
    return {
        "width": width,
        "height": height,
        "pixels": n,
        "sum": {"r": r, "g": g, "b": b},
        "shares": {"r": shares[0], "g": shares[1], "b": shares[2]},
        "ratio_normalised": {
            "r": r / ideal, "g": g / ideal, "b": b / ideal,
        },
        "deviation_percent": {
            "r": deviations[0], "g": deviations[1], "b": deviations[2],
        },
        "max_deviation_percent": max(deviations),
    }


def check_image(path: str, threshold: float = 3.0, crop=None,
                backend: str = "auto") -> dict:
    if backend == "pil" or backend == "auto":
        try:
            width, height, rgb = decode_png_pil(path)
            used = "pil"
        except ImportError:
            if backend == "pil":
                raise ImageError("--backend pil 需要安装 Pillow")
            width, height, rgb = decode_png_stdlib(path)
            used = "stdlib"
    elif backend == "stdlib":
        width, height, rgb = decode_png_stdlib(path)
        used = "stdlib"
    else:
        raise ImageError("未知 backend: %s" % backend)
    result = analyse_rgb(width, height, rgb, crop)
    result.update({
        "image": path,
        "crop": list(crop) if crop else None,
        "backend": used,
        "threshold_percent": threshold,
        "pass": result["max_deviation_percent"] <= threshold,
    })
    return result


def format_report(res: dict) -> str:
    s = res["sum"]
    ratio = res["ratio_normalised"]
    dev = res["deviation_percent"]
    return (
        "%s\n"
        "  尺寸: %dx%d (%d 像素)  backend=%s%s\n"
        "  ΣRGB = %d : %d : %d  (归一化 1.000 : %.4f : %.4f)\n"
        "  通道偏差 R=%.2f%% G=%.2f%% B=%.2f%%  最大=%.2f%%  阈值=%.2f%%  => %s"
        % (
            res["image"], res["width"], res["height"], res["pixels"], res["backend"],
            (" crop=%r" % (res["crop"],)) if res.get("crop") else "",
            s["r"], s["g"], s["b"], ratio["g"], ratio["b"],
            dev["r"], dev["g"], dev["b"], res["max_deviation_percent"],
            res["threshold_percent"], "PASS" if res["pass"] else "FAIL",
        )
    )


# ---------------------------------------------------------------------------
# self-test: build PNGs in memory and validate both decoders
# ---------------------------------------------------------------------------
def _make_png(width: int, height: int, channels: int, pixels: bytes,
              filter_type: int = 0) -> bytes:
    """Minimal PNG writer used only by --self-test (filter 0; optionally filter 1)."""
    color_type = 2 if channels == 3 else 6
    raw = bytearray()
    stride = width * channels
    prior = bytes(stride)
    for y in range(height):
        line = pixels[y * stride:(y + 1) * stride]
        if filter_type == 0:
            raw.append(0)
            raw.extend(line)
            prior = line
        elif filter_type == 1:  # Sub
            raw.append(1)
            cur = bytearray(line)
            for i in range(len(line) - 1, channels - 1, -1):
                cur[i] = (cur[i] - cur[i - channels]) & 0xFF
            raw.extend(cur)
            prior = line
        elif filter_type == 2:  # Up
            raw.append(2)
            cur = bytearray(line)
            for i in range(len(line)):
                cur[i] = (cur[i] - prior[i]) & 0xFF
            raw.extend(cur)
            prior = line
        else:
            raise ValueError(filter_type)

    def chunk(ctype, payload):
        return (struct.pack(">I", len(payload)) + ctype + payload
                + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (PNG_SIGNATURE + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def self_test() -> int:
    import os
    import tempfile

    cases = []
    # 2x2 RGB neutral-ish: sums R=400 G=410 B=390
    pix = bytes([100, 100, 100, 100, 110, 90, 100, 100, 100, 100, 100, 100])
    cases.append((2, 2, 3, pix, (400, 410, 390)))
    # 3x2 RGBA: alpha bytes must be ignored
    rgba = bytes([10, 20, 30, 255, 40, 50, 60, 0, 70, 80, 90, 128,
                  1, 2, 3, 255, 4, 5, 6, 0, 7, 8, 9, 1])
    cases.append((3, 2, 4, rgba, (132, 165, 198)))

    tmpdir = tempfile.mkdtemp(prefix="wb-selftest-")
    failures = 0
    for idx, (w, h, ch, pixels, want) in enumerate(cases):
        for ft in (0, 1, 2):
            path = os.path.join(tmpdir, "case%d_f%d.png" % (idx, ft))
            with open(path, "wb") as fh:
                fh.write(_make_png(w, h, ch, pixels, ft))
            width, height, rgb = decode_png_stdlib(path)
            assert (width, height) == (w, h)
            got = (sum(rgb[0::3]), sum(rgb[1::3]), sum(rgb[2::3]))
            if got != want:
                print("FAIL stdlib case%d filter%d: %r != %r" % (idx, ft, got, want))
                failures += 1
            if idx == 0 and ft == 0:
                try:
                    from PIL import Image  # noqa: F401
                except ImportError:
                    pass
                else:
                    w2, h2, rgb2 = decode_png_pil(path)
                    got2 = (sum(rgb2[0::3]), sum(rgb2[1::3]), sum(rgb2[2::3]))
                    if (w2, h2, got2) != (w, h, want):
                        print("FAIL pil case%d: %r != %r" % (idx, (w2, h2, got2),
                                                             (w, h, want)))
                        failures += 1
    # crop + threshold logic
    res = analyse_rgb(2, 2, bytes(cases[0][3]))
    if res["sum"] != {"r": 400, "g": 410, "b": 390}:
        print("FAIL analyse sums %r" % (res["sum"],))
        failures += 1
    if abs(res["max_deviation_percent"]) < 0.1:
        print("FAIL non-neutral image should have deviation > 0")
        failures += 1
    neutral = bytes([50, 50, 50] * 4)
    res = analyse_rgb(2, 2, neutral)
    if any(abs(v) > 1e-9 for v in res["deviation_percent"].values()):
        print("FAIL neutral image deviation should be 0: %r" % res["deviation_percent"])
        failures += 1
    # crop: take only the first row (sums 200,200,200)
    res = analyse_rgb(2, 2, neutral, crop=(0, 0, 2, 1))
    if res["sum"] != {"r": 100, "g": 100, "b": 100} or res["pixels"] != 2:
        print("FAIL crop %r" % (res["sum"],))
        failures += 1
    if failures:
        print("white_balance self-test: FAIL (%d)" % failures)
        return 1
    print("white_balance self-test: PASS (filter 0/1/2, RGB/RGBA, crop, sums)")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Screenshot white-balance check (ΣR:ΣG:ΣB vs 1:1:1).")
    ap.add_argument("images", nargs="*", help="PNG 截图路径（可多个）")
    ap.add_argument("--threshold", type=float, default=3.0,
                    help="最大通道偏差阈值，单位 %%（默认 3.0，SPEC §7.9）")
    ap.add_argument("--crop", metavar="X,Y,W,H",
                    help="只统计该矩形区域（像素坐标）")
    ap.add_argument("--backend", choices=["auto", "pil", "stdlib"], default="auto",
                    help="PNG 解码后端（默认 auto：优先 Pillow，退回标准库）")
    ap.add_argument("--json", metavar="PATH", help="把结果写入 JSON 文件")
    ap.add_argument("--self-test", action="store_true", help="运行解码器自测")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()
    if not args.images:
        ap.error("至少给一个 PNG 截图路径（或 --self-test）")

    crop = None
    if args.crop:
        try:
            parts = [int(v) for v in args.crop.split(",")]
            if len(parts) != 4:
                raise ValueError
            crop = tuple(parts)
        except ValueError:
            ap.error("--crop 需要 X,Y,W,H 四个整数")

    results = []
    failed = 0
    for path in args.images:
        try:
            res = check_image(path, threshold=args.threshold, crop=crop,
                              backend=args.backend)
        except (ImageError, OSError) as exc:
            print("ERROR %s: %s" % (path, exc), file=sys.stderr)
            results.append({"image": path, "error": str(exc), "pass": False})
            failed += 1
            continue
        results.append(res)
        print(format_report(res))
        if not res["pass"]:
            failed += 1

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"threshold_percent": args.threshold, "results": results},
                      fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("JSON 结果已写入 %s" % args.json)

    if failed:
        print("\n白平衡检查: %d/%d 张截图 FAIL" % (failed, len(results)),
              file=sys.stderr)
        return 1
    print("\n白平衡检查: %d/%d 张截图 PASS（阈值 %.2f%%）"
          % (len(results), len(results), args.threshold))
    return 0


if __name__ == "__main__":
    sys.exit(main())
