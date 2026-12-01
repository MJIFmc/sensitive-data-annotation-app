#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""APK delivery verification (SPEC.md §7.10 / §7.11 / R13).

Checks performed (PASS / FAIL / SKIP each):

  1. APK 内无 native libs：zip 条目中不得出现 ``lib/`` 或 ``*.so``（纯 Java，架构无关，
     可在 aarch64 设备运行 —— R13）；同时记录 classes*.dex 与条目数。
  2. aapt2 dump badging：包名、versionCode/Name、minSdk(26)/targetSdk(34)，
     且 ``native-code`` 行必须不存在。
  3. 签名：``apksigner verify --print-certs`` 必须通过，记录证书主题/指纹。
  4. Manifest 权限：``aapt2 dump xmltree --file AndroidManifest.xml`` 中不得有
     ``uses-permission``（SPEC §6.5：Manifest 不申请任何 permission）。
  5. 设备端权限（可选，需 ``--device``/adb 可用）：``adb shell dumpsys package <pkg>``
     中 requested/granted 权限应为空、且不含危险权限；无设备时 SKIP。

v2.0（--expect-nmt）模式：
  lib/ 仅允许且必须包含 arm64-v8a 与 x86_64 两个 ABI，每个 ABI 必须有
  libonnxruntime.so + libonnxruntime4j_jni.so；badging 的 native-code 必须恰好是
  这两个 ABI；并校验 NMT 资产（4 个 int8 onnx 以 ZIP_STORED 未压缩存储、vocab.bin、
  NMT-NOTICE.txt）与词典回退 assets 仍存在；可附加 versionCode/versionName/体积断言。
  默认模式（v1.0/v1.1 交付语义）行为保持不变：不得有 lib/ 与 native-code。

Usage:
  python3 tools/verify_apk.py                        # 自动找 app/build/outputs/apk 下最新 APK
  python3 tools/verify_apk.py --apk app-release.apk --device
  python3 tools/verify_apk.py --apk x.apk --json docs/artifacts/verify_apk.json
  python3 tools/verify_apk.py --apk app-release.apk --device --expect-nmt \
      --expect-version-code 3 --expect-version-name 2.0 --expect-size-mb 250,270

Exit codes: 0 全部 PASS/SKIP，1 有 FAIL，2 工具/参数错误。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PACKAGE = "com.mjif.datannotation"

# v2.0 神经翻译（onnxruntime-android）原生库约束
NMT_ABIS = ("arm64-v8a", "x86_64")
NMT_REQUIRED_LIBS = ("libonnxruntime.so", "libonnxruntime4j_jni.so")
NMT_ONNX_SIZES = {"encoder": 52899742, "decoder": 60212804}

DANGEROUS_PERMISSIONS = {
    "android.permission.READ_EXTERNAL_STORAGE",
    "android.permission.WRITE_EXTERNAL_STORAGE",
    "android.permission.MANAGE_EXTERNAL_STORAGE",
    "android.permission.READ_MEDIA_IMAGES",
    "android.permission.READ_MEDIA_VIDEO",
    "android.permission.READ_MEDIA_AUDIO",
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
    "android.permission.CAMERA",
    "android.permission.RECORD_AUDIO",
    "android.permission.READ_CONTACTS",
    "android.permission.WRITE_CONTACTS",
    "android.permission.READ_SMS",
    "android.permission.SEND_SMS",
    "android.permission.CALL_PHONE",
    "android.permission.READ_PHONE_STATE",
    "android.permission.BODY_SENSORS",
    "android.permission.READ_CALENDAR",
    "android.permission.WRITE_CALENDAR",
    "android.permission.POST_NOTIFICATIONS",
}


class Check:
    def __init__(self, name: str, status: str, detail: str, data=None):
        self.name = name
        self.status = status  # PASS / FAIL / SKIP
        self.detail = detail
        self.data = data or {}

    def to_dict(self):
        return {"name": self.name, "status": self.status,
                "detail": self.detail, "data": self.data}


def _run(cmd, timeout=120):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout: %s" % " ".join(cmd)


def android_home() -> str:
    return (os.environ.get("ANDROID_HOME")
            or os.environ.get("ANDROID_SDK_ROOT")
            or os.path.expanduser("~/Android/Sdk"))


def _version_key(path: str):
    name = os.path.basename(os.path.dirname(path))
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-]", name))


def find_build_tool(name: str) -> str:
    """Locate aapt2/apksigner in $ANDROID_HOME/build-tools/<highest>/, else PATH."""
    candidates = glob.glob(os.path.join(android_home(), "build-tools", "*", name))
    exe = [c for c in candidates if os.path.isfile(c) and os.access(c, os.X_OK)]
    if exe:
        return sorted(exe, key=_version_key)[-1]
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(
        "找不到 %s（ANDROID_HOME=%s，build-tools 可能尚未安装）"
        % (name, android_home()))


def find_adb() -> str:
    candidates = [
        os.path.join(android_home(), "platform-tools", "adb"),
        shutil.which("adb") or "",
    ]
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    raise FileNotFoundError("找不到 adb（ANDROID_HOME=%s）" % android_home())


def default_apk() -> str:
    patterns = [
        os.path.join(APP_ROOT, "app", "build", "outputs", "apk", "release", "*.apk"),
        os.path.join(APP_ROOT, "app", "build", "outputs", "apk", "debug", "*.apk"),
    ]
    found = []
    for pat in patterns:
        found.extend(glob.glob(pat))
    found = [f for f in found if os.path.isfile(f)]
    if not found:
        return ""
    return max(found, key=os.path.getmtime)


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------
def check_zip_contents(apk: str, expect_nmt: bool = False) -> Check:
    name = "APK 原生库(ABI)" if expect_nmt else "APK 内无 native libs"
    try:
        with zipfile.ZipFile(apk) as zf:
            names = zf.namelist()
    except (OSError, zipfile.BadZipFile) as exc:
        return Check(name, "FAIL", "无法读取 APK: %s" % exc, {"expect_nmt": expect_nmt})
    native = [n for n in names if n.startswith("lib/") or n.endswith(".so")]
    dex = sorted(n for n in names if re.fullmatch(r"classes\d*\.dex", n))

    if expect_nmt:
        problems = []
        if not dex:
            problems.append("APK 内没有 classes*.dex")
        abis = set()
        for entry in native:
            parts = entry.split("/")
            if len(parts) >= 3 and parts[0] == "lib":
                abis.add(parts[1])
        if abis != set(NMT_ABIS):
            problems.append("lib ABI 应为 %r，实际 %r"
                            % (list(NMT_ABIS), sorted(abis)))
        for abi in NMT_ABIS:
            for lib in NMT_REQUIRED_LIBS:
                required = "lib/%s/%s" % (abi, lib)
                if required not in names:
                    problems.append("缺少 %s" % required)
        outside = [n for n in native
                   if not any(n.startswith("lib/%s/" % abi) for abi in NMT_ABIS)]
        if outside:
            problems.append("发现其他 ABI/原生库: %r" % outside[:10])
        data = {"native_entries": native[:50], "abis": sorted(abis),
                "required_libs": [("lib/%s/%s" % (abi, lib))
                                  for abi in NMT_ABIS for lib in NMT_REQUIRED_LIBS],
                "dex": dex, "entries": len(names), "expect_nmt": True}
        if problems:
            return Check(name, "FAIL", "；".join(problems), data)
        return Check(name, "PASS",
                     "lib 仅 ABI %r，两个 ABI 均含 %r；dex=%r，共 %d 个条目"
                     % (list(NMT_ABIS), list(NMT_REQUIRED_LIBS), dex, len(names)),
                     data)

    if native:
        return Check(name, "FAIL",
                     "发现 native 库（不满足 aarch64 兼容要求）: %r" % native[:10],
                     {"native_entries": native[:50], "dex": dex,
                      "entries": len(names)})
    if not dex:
        return Check(name, "FAIL",
                     "APK 内没有 classes*.dex，产物异常", {"entries": len(names)})
    return Check(name, "PASS",
                 "无 lib/ 与 *.so（纯 Java，架构无关）；dex=%r，共 %d 个条目"
                 % (dex, len(names)),
                 {"native_entries": [], "dex": dex, "entries": len(names)})


def check_badging(apk: str, aapt2: str, expect_pkg: str,
                  expect_min: int, expect_target: int,
                  expect_nmt: bool = False,
                  expect_version_code=None,
                  expect_version_name=None) -> Check:
    rc, out, err = _run([aapt2, "dump", "badging", apk])
    if rc != 0:
        return Check("aapt2 badging", "FAIL",
                     "aapt2 dump badging 失败(rc=%d): %s" % (rc, (err or out).strip()[:500]))
    info = {"package": None, "versionCode": None, "versionName": None,
            "sdkVersion": None, "targetSdkVersion": None,
            "native-code": None, "application-label": None,
            "launchable-activity": None}
    for line in out.splitlines():
        m = re.match(r"package: name='([^']*)' versionCode='([^']*)' "
                     r"versionName='([^']*)'", line)
        if m:
            info["package"], info["versionCode"], info["versionName"] = m.groups()
        # aapt2 prints "minSdkVersion:'26'" (older builds printed "sdkVersion:'26'")
        m = re.match(r"(?:min)?[sS]dkVersion:'([^']*)'", line)
        if m:
            info["sdkVersion"] = m.group(1)
        m = re.match(r"targetSdkVersion:'([^']*)'", line)
        if m:
            info["targetSdkVersion"] = m.group(1)
        m = re.match(r"native-code: ?(.*)", line)
        if m:
            info["native-code"] = m.group(1).strip()
        m = re.match(r"application-label:'([^']*)'", line)
        if m:
            info["application-label"] = m.group(1)
        m = re.match(r"launchable-activity: name='([^']*)'", line)
        if m:
            info["launchable-activity"] = m.group(1)

    problems = []
    if info["package"] != expect_pkg:
        problems.append("包名 %r != %r" % (info["package"], expect_pkg))
    if info["sdkVersion"] != str(expect_min):
        problems.append("minSdk %r != %d" % (info["sdkVersion"], expect_min))
    if info["targetSdkVersion"] != str(expect_target):
        problems.append("targetSdk %r != %d"
                        % (info["targetSdkVersion"], expect_target))
    if expect_nmt:
        native_abis = set(re.findall(r"'([^']+)'", info["native-code"] or ""))
        if native_abis != set(NMT_ABIS):
            problems.append("badging native-code 应为 %r，实际 %r"
                            % (list(NMT_ABIS), sorted(native_abis)))
    else:
        if info["native-code"] is not None:
            problems.append("badging 声明了 native-code=%r（不满足架构无关要求）"
                            % info["native-code"])
    if expect_version_code is not None and info["versionCode"] != str(expect_version_code):
        problems.append("versionCode %r != %r"
                        % (info["versionCode"], str(expect_version_code)))
    if expect_version_name is not None and info["versionName"] != str(expect_version_name):
        problems.append("versionName %r != %r"
                        % (info["versionName"], str(expect_version_name)))
    if not info["launchable-activity"]:
        problems.append("缺少 launcher activity")
    if problems:
        return Check("aapt2 badging", "FAIL", "；".join(problems), info)
    return Check("aapt2 badging", "PASS",
                 "package=%s versionCode=%s versionName=%s minSdk=%s targetSdk=%s "
                 "native-code=%r label=%r launcher=%s"
                 % (info["package"], info["versionCode"], info["versionName"],
                    info["sdkVersion"], info["targetSdkVersion"],
                    info["native-code"] or "无", info["application-label"],
                    info["launchable-activity"]), info)


def check_signature(apk: str, apksigner: str) -> Check:
    rc, out, err = _run([apksigner, "verify", "--print-certs", apk])
    text = (out or "") + (err or "")
    if rc != 0:
        return Check("APK 签名", "FAIL",
                     "apksigner verify 失败(rc=%d): %s" % (rc, text.strip()[:600]))
    certs = []
    for line in text.splitlines():
        if ("Signer #" in line and "certificate" in line) or "DN:" in line:
            certs.append(line.strip())
    digest = re.search(r"SHA-256 digest: ([0-9a-fA-F]+)", text)
    return Check("APK 签名", "PASS",
                 "apksigner verify 通过；%s"
                 % ("; ".join(certs[:3]) if certs else "证书信息见 data"),
                 {"certs": certs[:10],
                  "sha256": digest.group(1) if digest else None})


def check_apk_size(apk: str, min_bytes: int, max_bytes: int) -> Check:
    size = os.path.getsize(apk)
    mib = size / 1048576.0
    data = {"bytes": size, "mib": round(mib, 2),
            "min_bytes": min_bytes, "max_bytes": max_bytes}
    if size < min_bytes or size > max_bytes:
        return Check("APK 体积", "FAIL",
                     "APK 体积 %.2f MiB（%d B）不在 [%.2f, %.2f] MiB 范围"
                     % (mib, size, min_bytes / 1048576.0, max_bytes / 1048576.0), data)
    return Check("APK 体积", "PASS",
                 "APK 体积 %.2f MiB（%d B）在 [%.2f, %.2f] MiB 范围"
                 % (mib, size, min_bytes / 1048576.0, max_bytes / 1048576.0), data)


def check_nmt_assets(apk: str) -> Check:
    """v2.0：NMT 模型资产必须按 noCompress 未压缩存储，且词典回退资产仍存在。"""
    try:
        with zipfile.ZipFile(apk) as zf:
            infos = zf.infolist()
            names = set(zf.namelist())
    except (OSError, zipfile.BadZipFile) as exc:
        return Check("NMT 模型资产", "FAIL", "无法读取 APK: %s" % exc)
    problems = []
    expected = {}
    for direction in ("zh_en", "en_zh"):
        for kind in ("encoder", "decoder"):
            expected["assets/translate/nmt/%s/%s.onnx" % (direction, kind)] = \
                NMT_ONNX_SIZES[kind]
    onnx_data = []
    for name, want_size in expected.items():
        if name not in names:
            problems.append("缺少 %s" % name)
            continue
        info = zf.getinfo(name)
        if info.file_size != want_size:
            problems.append("%s 大小 %d != %d" % (name, info.file_size, want_size))
        stored = info.compress_type == zipfile.ZIP_STORED
        if not stored:
            problems.append("%s 未按 noCompress 存储（compress_type=%d）"
                            % (name, info.compress_type))
        onnx_data.append({"name": name, "file_size": info.file_size,
                          "compress_type": info.compress_type, "stored": stored})
    vocab = [i for i in infos
             if i.filename.startswith("assets/translate/nmt/")
             and i.filename.endswith("vocab.bin")]
    if len(vocab) != 2:
        problems.append("vocab.bin 数量 %d != 2: %r"
                        % (len(vocab), [v.filename for v in vocab]))
    for entry in vocab:
        if entry.file_size <= 0:
            problems.append("%s 为空" % entry.filename)
    if "assets/translate/NMT-NOTICE.txt" not in names:
        problems.append("缺少 assets/translate/NMT-NOTICE.txt")
    dict_assets = sorted(n for n in names
                         if n.startswith("assets/translate/")
                         and (n.endswith(".tsv") or n.endswith(".tsv.gz")))
    if not any("zh_en" in n for n in dict_assets):
        problems.append("缺少词典回退 zh_en 词表")
    if not any("en_zh" in n for n in dict_assets):
        problems.append("缺少词典回退 en_zh 词表")
    data = {"onnx": onnx_data,
            "vocab": [{"name": v.filename, "file_size": v.file_size} for v in vocab],
            "dict_assets": dict_assets}
    if problems:
        return Check("NMT 模型资产", "FAIL", "；".join(problems), data)
    return Check("NMT 模型资产", "PASS",
                 "4 个 int8 onnx 均以 ZIP_STORED 存储（%r）；vocab.bin×2；NMT-NOTICE；"
                 "词典回退词表 %r" % (sorted(expected), dict_assets), data)


def check_manifest_permissions(apk: str, aapt2: str) -> Check:
    rc, out, err = _run([aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", apk])
    if rc != 0:
        return Check("Manifest 权限", "FAIL",
                     "aapt2 dump xmltree 失败(rc=%d): %s"
                     % (rc, (err or out).strip()[:500]))
    # xmltree 里每个权限是一个 E: uses-permission (line=...) 元素；
    # 属性值形如 android:name(0x01010003)="android.permission.INTERNET"
    perm_elems = re.findall(r"E: uses-permission", out)
    names = sorted(set(re.findall(r"android\.permission\.[A-Z_0-9]+", out)))
    dangerous = sorted(set(names) & DANGEROUS_PERMISSIONS)
    data = {"uses_permission_elements": len(perm_elems),
            "permission_names": names, "dangerous_found": dangerous}
    if perm_elems:
        return Check("Manifest 权限", "FAIL",
                     "Manifest 申请了 %d 个权限（SPEC 要求零权限）：%r"
                     % (len(perm_elems), names or dangerous), data)
    return Check("Manifest 权限", "PASS",
                 "AndroidManifest.xml 中无 uses-permission（零权限，SAF 无需存储权限）",
                 data)


def check_device_permissions(pkg: str, adb: str) -> Check:
    rc, out, err = _run([adb, "shell", "dumpsys", "package", pkg])
    if rc != 0 or not out.strip():
        return Check("设备端权限", "SKIP",
                     "adb/dumpsys 不可用（rc=%d）：%s"
                     % (rc, (err or out).strip()[:300]))
    block = []
    collecting = False
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.endswith("permissions:"):
            collecting = "requested" in stripped or "granted" in stripped
            continue
        if collecting:
            if not stripped or stripped.endswith(":"):
                collecting = False
                continue
            block.append(stripped)
    requested = [p for p in block if p.startswith("android.permission.")]
    dangerous = [p for p in requested
                 if any(p.startswith(d) for d in DANGEROUS_PERMISSIONS)]
    data = {"requested": requested, "dangerous": dangerous}
    if dangerous:
        return Check("设备端权限", "FAIL",
                     "设备端存在危险权限：%r" % dangerous, data)
    if requested:
        return Check("设备端权限", "FAIL",
                     "设备端存在权限申请（SPEC 要求零权限）：%r" % requested, data)
    return Check("设备端权限", "PASS",
                 "dumpsys package %s：requested/granted 权限为空" % pkg, data)


# ---------------------------------------------------------------------------
# self-test (no device / no APK needed)
# ---------------------------------------------------------------------------
def self_test() -> int:
    import tempfile

    failures = 0
    tmpdir = tempfile.mkdtemp(prefix="verify-apk-selftest-")

    def expect(cond, msg):
        nonlocal failures
        if not cond:
            print("FAIL: " + msg)
            failures += 1

    # version ordering: 34.0.0 < 36.0.0 < 36.1.1
    expect(_version_key("/x/build-tools/36.1.1/aapt2")
           > _version_key("/x/build-tools/36.0.0/aapt2")
           > _version_key("/x/build-tools/34.0.0/aapt2"),
           "aapt2 build-tools 版本排序")

    # pure-Java APK: classes.dex + resources, no lib/
    pure = os.path.join(tmpdir, "pure.apk")
    with zipfile.ZipFile(pure, "w") as zf:
        zf.writestr("classes.dex", b"dex\n035\x00")
        zf.writestr("AndroidManifest.xml", b"\x00\x01")
        zf.writestr("resources.arsc", b"\x00")
    res = check_zip_contents(pure)
    expect(res.status == "PASS", "纯 Java APK 应无 native libs（%s: %s）"
           % (res.status, res.detail))

    # APK with a native library must FAIL
    native = os.path.join(tmpdir, "native.apk")
    with zipfile.ZipFile(native, "w") as zf:
        zf.writestr("classes.dex", b"dex\n035\x00")
        zf.writestr("lib/arm64-v8a/libfoo.so", b"\x7fELF")
    res = check_zip_contents(native)
    expect(res.status == "FAIL", "含 lib/ 的 APK 应 FAIL（%s）" % res.status)

    # APK without dex must FAIL
    nodex = os.path.join(tmpdir, "nodex.apk")
    with zipfile.ZipFile(nodex, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"\x00")
    res = check_zip_contents(nodex)
    expect(res.status == "FAIL", "无 classes.dex 的 APK 应 FAIL（%s）" % res.status)

    # not-an-apk file -> FAIL, never crash
    bogus = os.path.join(tmpdir, "bogus.apk")
    with open(bogus, "wb") as fh:
        fh.write(b"not a zip")
    expect(check_zip_contents(bogus).status == "FAIL", "损坏 APK 应 FAIL 不崩溃")

    # empty auto-discovery must not point at a non-file
    found = default_apk()
    expect(found == "" or os.path.isfile(found), "default_apk 返回值")

    # tools missing -> find_build_tool raises FileNotFoundError (not crash)
    old = os.environ.get("ANDROID_HOME")
    os.environ["ANDROID_HOME"] = "/nonexistent-sdk"
    try:
        find_build_tool("definitely-not-a-tool-xyz")
    except FileNotFoundError:
        pass
    else:
        print("FAIL: 找不到工具时应抛 FileNotFoundError")
        failures += 1
    finally:
        if old is None:
            os.environ.pop("ANDROID_HOME", None)
        else:
            os.environ["ANDROID_HOME"] = old

    # --- v2.0 --expect-nmt：ABI/ORT 原生库约束 ---
    nmt_ok = os.path.join(tmpdir, "nmt-ok.apk")
    with zipfile.ZipFile(nmt_ok, "w") as zf:
        zf.writestr("classes.dex", b"dex\n035\x00")
        for abi in ("arm64-v8a", "x86_64"):
            for lib in ("libonnxruntime.so", "libonnxruntime4j_jni.so"):
                zf.writestr("lib/%s/%s" % (abi, lib), b"\x7fELF")
    expect(check_zip_contents(nmt_ok, expect_nmt=True).status == "PASS",
           "v2.0 nmt APK（arm64-v8a+x86_64+ORT 双库）应 PASS")
    expect(check_zip_contents(nmt_ok).status == "FAIL",
           "含 lib 的 APK 在默认（v1.x 纯 Java）语义下应 FAIL")

    nmt_missing = os.path.join(tmpdir, "nmt-missing.apk")
    with zipfile.ZipFile(nmt_missing, "w") as zf:
        zf.writestr("classes.dex", b"dex\n035\x00")
        zf.writestr("lib/arm64-v8a/libonnxruntime.so", b"\x7fELF")
    expect(check_zip_contents(nmt_missing, expect_nmt=True).status == "FAIL",
           "缺少 x86_64 ABI / jni 库应 FAIL")

    nmt_extra = os.path.join(tmpdir, "nmt-extra.apk")
    with zipfile.ZipFile(nmt_extra, "w") as zf:
        zf.writestr("classes.dex", b"dex\n035\x00")
        for abi in ("arm64-v8a", "x86_64", "armeabi-v7a"):
            for lib in ("libonnxruntime.so", "libonnxruntime4j_jni.so"):
                zf.writestr("lib/%s/%s" % (abi, lib), b"\x7fELF")
    expect(check_zip_contents(nmt_extra, expect_nmt=True).status == "FAIL",
           "出现额外 ABI（armeabi-v7a）应 FAIL")

    # APK 体积断言
    tiny = os.path.join(tmpdir, "tiny.apk")
    with open(tiny, "wb") as fh:
        fh.write(b"x" * 10)
    expect(check_apk_size(tiny, 1, 20).status == "PASS", "体积在范围内应 PASS")
    expect(check_apk_size(tiny, 100, 200).status == "FAIL", "体积越界应 FAIL")

    if failures:
        print("verify_apk self-test: FAIL (%d)" % failures)
        return 1
    print("verify_apk self-test: PASS (纯 Java/NMT ABI/体积/版本排序/工具缺失路径)")
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="APK delivery verification")
    ap.add_argument("--apk", help="APK 路径；缺省自动选择 app/build/outputs/apk 下最新文件")
    ap.add_argument("--package", default=DEFAULT_PACKAGE)
    ap.add_argument("--expect-min-sdk", type=int, default=26)
    ap.add_argument("--expect-target-sdk", type=int, default=34)
    ap.add_argument("--device", action="store_true",
                    help="额外用 adb dumpsys 检查设备端权限")
    ap.add_argument("--expect-nmt", action="store_true",
                    help="v2.0 语义：lib 仅 arm64-v8a/x86_64 + ORT 原生库，"
                         "badging native-code 必须为这两个 ABI，并校验 NMT 模型资产")
    ap.add_argument("--expect-version-code", help="断言 versionCode（如 3）")
    ap.add_argument("--expect-version-name", help="断言 versionName（如 2.0）")
    ap.add_argument("--expect-size-mb", metavar="MIN,MAX",
                    help="断言 APK 体积范围（MiB，如 250,270）")
    ap.add_argument("--json", metavar="PATH", help="把结果写入 JSON")
    ap.add_argument("--self-test", action="store_true",
                    help="无 APK/设备自测（zip 探测、版本排序、工具缺失路径）")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    apk = args.apk or default_apk()
    if not apk or not os.path.isfile(apk):
        print("ERROR: 找不到 APK（--apk 或先构建）。自动查找目录: %s"
              % os.path.join(APP_ROOT, "app", "build", "outputs", "apk"), file=sys.stderr)
        return 2
    apk = os.path.abspath(apk)
    print("APK: %s (%d bytes)\n" % (apk, os.path.getsize(apk)))

    size_range = None
    if args.expect_size_mb:
        try:
            parts = [float(v) for v in args.expect_size_mb.split(",")]
            if len(parts) != 2:
                raise ValueError
            size_range = (int(parts[0] * 1024 * 1024), int(parts[1] * 1024 * 1024))
        except ValueError:
            ap.error("--expect-size-mb 需要 MIN,MAX 两个数字（MiB）")

    checks = [check_zip_contents(apk, expect_nmt=args.expect_nmt)]
    if args.expect_nmt:
        checks.append(check_nmt_assets(apk))
    if size_range is not None:
        checks.append(check_apk_size(apk, size_range[0], size_range[1]))
    aapt2 = apksigner = None
    try:
        aapt2 = find_build_tool("aapt2")
    except FileNotFoundError as exc:
        checks.append(Check("aapt2 badging", "FAIL", str(exc)))
        checks.append(Check("Manifest 权限", "FAIL", str(exc)))
    else:
        checks.append(check_badging(apk, aapt2, args.package,
                                    args.expect_min_sdk, args.expect_target_sdk,
                                    expect_nmt=args.expect_nmt,
                                    expect_version_code=args.expect_version_code,
                                    expect_version_name=args.expect_version_name))
        checks.append(check_manifest_permissions(apk, aapt2))
    try:
        apksigner = find_build_tool("apksigner")
    except FileNotFoundError as exc:
        checks.append(Check("APK 签名", "FAIL", str(exc)))
    else:
        checks.append(check_signature(apk, apksigner))

    if args.device:
        try:
            adb = find_adb()
        except FileNotFoundError as exc:
            checks.append(Check("设备端权限", "SKIP", str(exc)))
        else:
            checks.append(check_device_permissions(args.package, adb))
    else:
        checks.append(Check("设备端权限", "SKIP", "未指定 --device（导入/导出 E2E 阶段再查）"))

    width = max(len(c.name) for c in checks)
    for c in checks:
        print("[%s] %-*s  %s" % (c.status, width, c.name, c.detail))

    fails = [c for c in checks if c.status == "FAIL"]
    skips = [c for c in checks if c.status == "SKIP"]
    print("\n结论: %d PASS / %d FAIL / %d SKIP"
          % (len(checks) - len(fails) - len(skips), len(fails), len(skips)))

    if args.json:
        report = {"apk": apk, "size": os.path.getsize(apk),
                  "mode": "nmt" if args.expect_nmt else "pure-java",
                  "expected_size_bytes": list(size_range) if size_range else None,
                  "package_expected": args.package,
                  "expect_min_sdk": args.expect_min_sdk,
                  "expect_target_sdk": args.expect_target_sdk,
                  "checks": [c.to_dict() for c in checks],
                  "pass": not fails}
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("JSON 结果已写入 %s" % args.json)

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
