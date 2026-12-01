#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Minimal adb + `uiautomator dump` driver used by the annotation-APP E2E tests.

No third-party dependency: the UI hierarchy is obtained with
``adb shell uiautomator dump`` and parsed with :mod:`xml.etree.ElementTree`.
All actions are plain ``adb shell input`` commands, so anything a human could do
on the emulator can be scripted.

Typical use::

    from ui import UiDevice
    ui = UiDevice()
    ui.wait_for_device()
    ui.ensure_unlocked()
    ui.start_activity("com.mjif.datannotation/.MainActivity")
    ui.wait_text("导入内容输入表格")
    ui.click_text("导入内容输入表格")

``--self-test`` exercises the XML/bounds parsing logic without any device.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

DEFAULT_PACKAGE = "com.mjif.datannotation"
REMOTE_DUMP = "/data/local/tmp/window_dump.xml"


class UiError(Exception):
    """Raised when the device or UI cannot be driven as expected."""


# ---------------------------------------------------------------------------
# UI node wrapper
# ---------------------------------------------------------------------------
class Node:
    """One accessibility node from a ``uiautomator dump``."""

    __slots__ = ("elem", "tree")

    def __init__(self, elem: ET.Element, tree: "UiTree" = None):
        self.elem = elem
        self.tree = tree

    # -- attributes ---------------------------------------------------
    @property
    def text(self) -> str:
        return self.elem.get("text", "")

    @property
    def desc(self) -> str:
        return self.elem.get("content-desc", "")

    @property
    def rid(self) -> str:
        return self.elem.get("resource-id", "")

    @property
    def cls(self) -> str:
        return self.elem.get("class", "")

    @property
    def package(self) -> str:
        return self.elem.get("package", "")

    @property
    def clickable(self) -> bool:
        return self.elem.get("clickable") == "true"

    @property
    def enabled(self) -> bool:
        return self.elem.get("enabled") == "true"

    @property
    def checked(self) -> bool:
        return self.elem.get("checked") == "true"

    @property
    def scrollable(self) -> bool:
        return self.elem.get("scrollable") == "true"

    @property
    def selected(self) -> bool:
        return self.elem.get("selected") == "true"

    @property
    def bounds(self):
        return parse_bounds(self.elem.get("bounds", ""))

    @property
    def center(self):
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    @property
    def width(self) -> int:
        x1, _, x2, _ = self.bounds
        return x2 - x1

    @property
    def height(self) -> int:
        _, y1, _, y2 = self.bounds
        return y2 - y1

    def ancestors(self):
        """Not available in flat ElementTree; returns [] (compat helper)."""
        return []

    def descendants(self):
        out = []
        for sub in self.elem.iter():
            if sub is not self.elem:
                out.append(Node(sub, self.tree))
        return out

    def find(self, **kwargs):
        return match_nodes(self.descendants(), **kwargs)

    def find_one(self, **kwargs):
        found = self.find(**kwargs)
        return found[0] if found else None

    def label(self) -> str:
        return self.text or self.desc or self.rid or self.cls

    def __repr__(self) -> str:
        return ("Node(cls=%r, text=%r, desc=%r, rid=%r, bounds=%r)"
                % (self.cls, _short(self.text), _short(self.desc),
                   _short(self.rid), self.bounds))


def _short(value: str, limit: int = 60) -> str:
    if len(value) <= limit:
        return value
    return value[:limit] + "…(%d chars)" % len(value)


def parse_bounds(text: str):
    """Parse uiautomator bounds ``[x1,y1][x2,y2]`` -> (x1, y1, x2, y2)."""
    m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", text.strip())
    if not m:
        raise UiError("无法解析节点 bounds: %r" % text)
    return tuple(int(v) for v in m.groups())


class UiTree:
    """Parsed UI hierarchy with flattened node list."""

    def __init__(self, xml_text: str):
        try:
            hierarchy = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise UiError("uiautomator XML 解析失败: %s\n前 300 字符: %r"
                          % (exc, xml_text[:300]))
        # The document root is <hierarchy rotation="…"><node …/></hierarchy>.
        # Some Android versions put several top-level <node> elements under
        # <hierarchy> (one per window, e.g. an AlertDialog over the activity), so
        # collect them all instead of silently dropping extra windows.  Tolerate
        # dumps whose root element is already <node>.
        if hierarchy.tag == "node":
            tops = [hierarchy]
        else:
            tops = [child for child in hierarchy if child.tag == "node"]
            if not tops:
                tops = [hierarchy]
        self.root_elem = tops[0]
        self.root = Node(self.root_elem, self)
        self.nodes = []
        for top in tops:
            for elem in top.iter():
                self.nodes.append(Node(elem, self))
        self.xml_text = xml_text

    def find(self, **kwargs):
        return match_nodes(self.nodes, **kwargs)

    def find_one(self, **kwargs):
        found = self.find(**kwargs)
        return found[0] if found else None

    def dump(self, max_nodes: int = 200) -> str:
        """Compact human-readable rendering (for failure evidence)."""
        lines = []
        for n in self.nodes[:max_nodes]:
            bits = ["%s" % n.cls.split(".")[-1]]
            if n.text:
                bits.append("text=%r" % _short(n.text, 80))
            if n.desc:
                bits.append("desc=%r" % _short(n.desc, 80))
            if n.rid:
                bits.append("id=%s" % n.rid.split("/")[-1])
            if n.clickable:
                bits.append("clickable")
            if not n.enabled:
                bits.append("disabled")
            bits.append("bounds=%r" % (n.bounds,))
            lines.append("  ".join(bits))
        if len(self.nodes) > max_nodes:
            lines.append("… 共 %d 个节点，已截断" % len(self.nodes))
        return "\n".join(lines)


def match_nodes(nodes, text=None, contains=None, desc=None, desc_contains=None,
                rid=None, rid_contains=None, cls=None, cls_contains=None,
                clickable=None, enabled=None, scrollable=None, selected=None):
    """Filter nodes by accessibility attributes.

    ``text``/``desc``/``rid``/``cls`` are exact matches; the ``*_contains``
    variants are case-sensitive substrings (use ``text_re`` for regex).
    """
    out = []
    for n in nodes:
        if text is not None and n.text != text:
            continue
        if contains is not None and contains not in n.text:
            continue
        if desc is not None and n.desc != desc:
            continue
        if desc_contains is not None and desc_contains not in n.desc:
            continue
        if rid is not None and n.rid != rid:
            continue
        if rid_contains is not None and rid_contains not in n.rid:
            continue
        if cls is not None and n.cls != cls:
            continue
        if cls_contains is not None and cls_contains not in n.cls:
            continue
        if clickable is not None and n.clickable != clickable:
            continue
        if enabled is not None and n.enabled != enabled:
            continue
        if scrollable is not None and n.scrollable != scrollable:
            continue
        if selected is not None and n.selected != selected:
            continue
        out.append(n)
    return out


def match_regex(nodes, pattern: str, field: str = "text"):
    """Filter nodes whose text/content-desc/rid matches a regex."""
    rx = re.compile(pattern)
    out = []
    for n in nodes:
        value = {"text": n.text, "desc": n.desc, "rid": n.rid,
                 "cls": n.cls}[field]
        if rx.search(value):
            out.append(n)
    return out


# ---------------------------------------------------------------------------
# device wrapper
# ---------------------------------------------------------------------------
class UiDevice:
    def __init__(self, serial: str = None, adb: str = None, timeout: float = 15.0):
        self.serial = serial
        self.adb = adb or self._find_adb()
        self.timeout = timeout

    # -- process plumbing --------------------------------------------
    @staticmethod
    def _find_adb() -> str:
        home = (os.environ.get("ANDROID_HOME")
                or os.environ.get("ANDROID_SDK_ROOT")
                or os.path.expanduser("~/Android/Sdk"))
        candidates = [os.path.join(home, "platform-tools", "adb"),
                      shutil.which("adb") or ""]
        for c in candidates:
            if c and os.path.isfile(c) and os.access(c, os.X_OK):
                return c
        raise UiError("找不到 adb：ANDROID_HOME=%s（Lead 安装 SDK 后此工具才可用）"
                      % home)

    def _base(self):
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        return cmd

    def shell(self, *args, timeout=60, acceptable=(0,)):
        """Run `adb shell <args...>`; returns stdout text (stripped)."""
        cmd = self._base() + ["shell"] + [str(a) for a in args]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise UiError("adb shell 超时: %s" % " ".join(cmd)) from exc
        if proc.returncode not in acceptable:
            raise UiError("adb shell 失败(rc=%d): %s\nstdout=%r\nstderr=%r"
                          % (proc.returncode, " ".join(cmd),
                             proc.stdout[-800:], proc.stderr[-800:]))
        return proc.stdout.strip()

    def exec_out(self, *args, timeout=60) -> bytes:
        """Run `adb exec-out <args...>`; returns raw stdout bytes."""
        cmd = self._base() + ["exec-out"] + [str(a) for a in args]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise UiError("adb exec-out 超时: %s" % " ".join(cmd)) from exc
        if proc.returncode != 0:
            raise UiError("adb exec-out 失败(rc=%d): %s\nstderr=%s"
                          % (proc.returncode, " ".join(cmd),
                             proc.stderr.decode("utf-8", "replace")[-800:]))
        return proc.stdout

    # -- device lifecycle --------------------------------------------
    def wait_for_device(self, timeout: float = 120.0) -> None:
        try:
            subprocess.run(self._base() + ["wait-for-device"],
                           capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise UiError("等待设备超时（%ss）" % timeout) from exc
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                boot = self.shell("getprop", "sys.boot_completed")
            except UiError:
                boot = ""
            if boot.strip() == "1":
                return
            time.sleep(1.0)
        raise UiError("设备未在 %ss 内完成启动" % timeout)

    def device_info(self) -> dict:
        info = {"serial": self.serial, "sdk": None, "release": None,
                "model": None, "size": None, "adb": self.adb}
        try:
            info["sdk"] = int(self.shell("getprop", "ro.build.version.sdk") or 0)
            info["release"] = self.shell("getprop", "ro.build.version.release")
            info["model"] = self.shell("getprop", "ro.product.model")
            info["size"] = self.wm_size()
        except UiError:
            pass
        return info

    def wm_size(self):
        out = self.shell("wm", "size")
        m = re.search(r"(\d+)x(\d+)", out)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2)))

    def ensure_unlocked(self) -> None:
        """Wake the screen and dismiss the keyguard if present."""
        self.shell("input", "keyevent", "KEYCODE_WAKEUP", acceptable=(0, 1))
        for _ in range(3):
            try:
                focus = self.current_focus()
            except UiError:
                focus = ""
            if "keyguard" not in focus.lower() and "notification" not in focus.lower():
                break
            self.shell("wm", "dismiss-keyguard", acceptable=(0, 1))
            time.sleep(0.8)
        # make sure the launcher is up and no system dialog covers the screen
        self.shell("input", "keyevent", "KEYCODE_HOME", acceptable=(0, 1))
        time.sleep(0.5)

    def is_installed(self, package: str = DEFAULT_PACKAGE) -> bool:
        out = self.shell("pm", "path", package, acceptable=(0, 1))
        return out.startswith("package:")

    def start_activity(self, component: str, extra_args=()) -> str:
        cmd = ["am", "start", "-W"]
        for a in extra_args:
            cmd.extend(a.split())
        cmd += ["-n", component]
        return self.shell(*cmd, timeout=60)

    def force_stop(self, package: str = DEFAULT_PACKAGE) -> None:
        self.shell("am", "force-stop", package)

    def clear_app_data(self, package: str = DEFAULT_PACKAGE) -> bool:
        out = self.shell("pm", "clear", package, acceptable=(0, 1))
        return "success" in out.lower()

    def current_focus(self) -> str:
        for args in (("dumpsys", "window", "windows"), ("dumpsys", "window")):
            try:
                out = self.shell(*args, acceptable=(0, 1))
            except UiError:
                continue
            for line in out.splitlines():
                if "mCurrentFocus" in line or "mFocusedApp" in line:
                    return line.strip()
        return ""

    def current_package(self) -> str:
        focus = self.current_focus()
        m = re.search(r"u\d+ ([A-Za-z0-9_.]+)/", focus)
        return m.group(1) if m else ""

    def current_activity(self) -> str:
        out = self.shell("dumpsys", "activity", "activities", acceptable=(0, 1))
        for line in out.splitlines():
            m = re.search(r"(mResumedActivity|topResumedActivity).*?"
                          r"u\d+ ([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", line)
            if m:
                return "%s/%s" % (m.group(2), m.group(3))
        # fallback: parse the window focus line (works on newer Android shells)
        focus = self.current_focus()
        m = re.search(r"u\d+ ([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", focus)
        if m:
            return "%s/%s" % (m.group(1), m.group(2))
        return ""

    def wait_activity(self, component_substr: str, timeout: float = 20.0) -> str:
        deadline = time.time() + timeout
        last = ""
        while time.time() < deadline:
            last = self.current_activity()
            if component_substr in last:
                return last
            time.sleep(0.4)
        raise UiError("等待 Activity %r 超时（当前 %r）" % (component_substr, last))

    # -- files ------------------------------------------------------
    def push(self, local: str, remote: str) -> None:
        proc = subprocess.run(self._base() + ["push", local, remote],
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise UiError("adb push 失败: %s -> %s\n%s"
                          % (local, remote, proc.stderr[-500:]))

    def pull(self, remote: str, local: str) -> None:
        proc = subprocess.run(self._base() + ["pull", remote, local],
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise UiError("adb pull 失败: %s -> %s\n%s"
                          % (remote, local, proc.stderr[-500:]))

    def remote_exists(self, remote: str) -> bool:
        rc = subprocess.run(self._base() + ["shell", "ls", remote],
                            capture_output=True, text=True).returncode
        return rc == 0

    def rm_remote(self, remote: str) -> None:
        self.shell("rm", "-f", remote, acceptable=(0, 1))

    # -- uiautomator dump -------------------------------------------
    def dump_xml(self, retries: int = 4) -> str:
        last_err = ""
        for attempt in range(retries):
            try:
                out = self.shell("uiautomator", "dump", REMOTE_DUMP,
                                 timeout=45, acceptable=(0, 1))
            except UiError as exc:
                last_err = str(exc)
                out = ""
            if "dumped to" in out or "dumped" in out.lower():
                try:
                    raw = self.exec_out("cat", REMOTE_DUMP)
                    if raw.strip():
                        return raw.decode("utf-8", "replace")
                    last_err = "dump 文件为空"
                except UiError as exc:
                    last_err = str(exc)
            else:
                last_err = out or last_err or "uiautomator dump 未成功"
            time.sleep(1.0)
        raise UiError("uiautomator dump 失败（重试 %d 次）：%s" % (retries, last_err))

    def dump(self) -> UiTree:
        return UiTree(self.dump_xml())

    def find(self, **kwargs):
        return self.dump().find(**kwargs)

    def find_one(self, **kwargs):
        return self.dump().find_one(**kwargs)

    def wait_for(self, finder, timeout: float = None, desc: str = ""):
        """Poll the hierarchy until ``finder(tree)`` returns a node."""
        timeout = self.timeout if timeout is None else timeout
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            try:
                tree = self.dump()
            except UiError as exc:
                last_error = str(exc)
                time.sleep(0.6)
                continue
            node = finder(tree)
            if node is not None:
                return node
            time.sleep(0.5)
        raise UiError("等待 UI 元素超时（%ss）：%s%s"
                      % (timeout, desc,
                         ("；最后一次 dump 错误: " + last_error) if last_error else ""))

    def wait_text(self, text: str, timeout: float = None, contains: bool = False):
        if contains:
            finder = lambda t: t.find_one(contains=text)  # noqa: E731
        else:
            finder = lambda t: t.find_one(text=text)  # noqa: E731
        return self.wait_for(finder, timeout, "text=%r contains=%s" % (text, contains))

    def wait_text_gone(self, text: str, timeout: float = None) -> None:
        deadline = time.time() + (self.timeout if timeout is None else timeout)
        while time.time() < deadline:
            try:
                tree = self.dump()
            except UiError:
                time.sleep(0.5)
                continue
            if not tree.find(contains=text):
                return
            time.sleep(0.5)
        raise UiError("等待文本消失超时：%r" % text)

    def wait_desc(self, desc_part: str, timeout: float = None):
        return self.wait_for(lambda t: t.find_one(desc_contains=desc_part),
                             timeout, "desc contains %r" % desc_part)

    # -- actions -----------------------------------------------------
    def tap_xy(self, x: int, y: int) -> None:
        self.shell("input", "tap", str(int(x)), str(int(y)))

    def tap_node(self, node: Node) -> None:
        x, y = node.center
        if node.width <= 0 or node.height <= 0:
            # walk up to a node with a real size
            if node.tree is not None:
                for parent in node.tree.nodes:
                    if (parent.elem is not node.elem
                            and parent.bounds[0] <= x <= parent.bounds[2]
                            and parent.bounds[1] <= y <= parent.bounds[3]
                            and parent.width > 0 and parent.height > 0):
                        x, y = parent.center
                        break
        if x <= 0 and y <= 0:
            raise UiError("节点无可点击坐标: %r" % (node,))
        self.tap_xy(x, y)

    def click_text(self, text: str, contains: bool = False,
                   timeout: float = 15.0, index: int = 0) -> Node:
        nodes = self.wait_for(
            lambda t: (t.find(text=text) or t.find(contains=text)
                       if contains else t.find(text=text)),
            timeout, "可点击文本 %r" % text)
        node = nodes if isinstance(nodes, Node) else None
        if node is None:  # pragma: no cover - defensive
            raise UiError("找不到文本 %r" % text)
        self.tap_node(node)
        return node

    def click_desc(self, desc: str, contains: bool = True,
                   timeout: float = 15.0) -> Node:
        node = self.wait_for(lambda t: t.find_one(desc_contains=desc) if contains
                             else t.find_one(desc=desc),
                             timeout, "content-desc %r" % desc)
        self.tap_node(node)
        return node

    def click_rid(self, rid_part: str, timeout: float = 15.0) -> Node:
        node = self.wait_for(lambda t: t.find_one(rid_contains=rid_part),
                             timeout, "resource-id %r" % rid_part)
        self.tap_node(node)
        return node

    def press(self, key: str, times: int = 1) -> None:
        for _ in range(times):
            self.shell("input", "keyevent", key)
            time.sleep(0.15)

    def back(self) -> None:
        self.press("KEYCODE_BACK")

    def home(self) -> None:
        self.press("KEYCODE_HOME")

    def keyevent_int(self, code: int) -> None:
        self.shell("input", "keyevent", str(code))

    def input_text(self, text: str) -> None:
        """Type ASCII text into the focused field (``input text`` limitation)."""
        if re.search(r"[^A-Za-z0-9._\-/@:,+=]", text):
            raise UiError("adb `input text` 仅支持 ASCII，收到 %r（中文请改用其他方式）"
                          % text)
        self.shell("input", "text", text.replace(" ", "%s"))

    def clear_focused_text(self, max_chars: int = 120) -> None:
        """Move caret to end and delete up to ``max_chars`` characters.

        All KEYCODE_DEL presses are sent in one ``input keyevent`` call to keep
        the round-trip count low (each adb shell call costs ~50-100 ms).
        """
        self.press("KEYCODE_MOVE_END")
        codes = ["KEYCODE_DEL"] * int(max_chars)
        # adb's input command accepts multiple keycodes: `input keyevent A A A…`
        self.shell("input", "keyevent", *codes)

    def swipe(self, x1: int, y1: int, x2: int, y2: int,
              duration_ms: int = 350) -> None:
        self.shell("input", "swipe", str(int(x1)), str(int(y1)),
                   str(int(x2)), str(int(y2)), str(int(duration_ms)))

    def scroll_vertical(self, down: bool = True, ratio: float = 0.7) -> None:
        size = self.wm_size()
        if not size:
            raise UiError("无法获取屏幕尺寸")
        w, h = size
        x = w // 2
        if down:
            self.swipe(x, int(h * (1 - ratio / 2)), x, int(h * (ratio / 2)))
        else:
            self.swipe(x, int(h * (ratio / 2)), x, int(h * (1 - ratio / 2)))

    # -- screenshots ------------------------------------------------
    def screenshot(self, path: str = None) -> bytes:
        data = self.exec_out("screencap", "-p", timeout=60)
        if not data.startswith(b"\x89PNG"):
            raise UiError("screencap 返回的不是 PNG（%d 字节，开头 %r）"
                          % (len(data), data[:16]))
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        return data

    def screen_size(self):
        return self.wm_size()

    def dismiss_ime(self, max_tries: int = 3) -> bool:
        """Hide the soft keyboard if it is shown; returns True if it was shown."""
        shown_any = False
        for _ in range(max_tries):
            try:
                out = self.shell("dumpsys", "input_method", acceptable=(0, 1))
            except UiError:
                return shown_any
            shown = "mInputShown=true" in out or "isInputViewShown=true" in out
            if not shown:
                return shown_any
            shown_any = True
            self.back()
            time.sleep(0.5)
        return shown_any

    def getprop(self, key: str) -> str:
        return self.shell("getprop", key, acceptable=(0, 1))

    def dumpsys(self, *args) -> str:
        return self.shell("dumpsys", *args, acceptable=(0, 1))


# ---------------------------------------------------------------------------
# self-test (no device)
# ---------------------------------------------------------------------------
SAMPLE_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[0,0][1080,2400]">
    <node index="0" text="第 1 / 28 题" resource-id="com.mjif.datannotation:id/tv_page_indicator" class="android.widget.TextView" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,100][500,160]" />
    <node index="1" text="刚才,测试" resource-id="com.mjif.datannotation:id/card_seq" class="android.widget.TextView" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,400][1040,520]" />
    <node index="2" text="小题 1 文本" resource-id="com.mjif.datannotation:id/tv_question_text" class="android.widget.TextView" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,800][1040,900]" />
    <node index="3" text="是" resource-id="com.mjif.datannotation:id/btn_yes" class="android.widget.Button" package="com.mjif.datannotation" content-desc="小题1 答案:是" checkable="false" checked="false" clickable="true" enabled="false" focusable="true" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[40,900][200,1000]" />
    <node index="4" text="导出" resource-id="com.mjif.datannotation:id/btn_export" class="android.widget.Button" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="true" enabled="true" focusable="true" focused="false" scrollable="false" long-clickable="false" password="false" selected="false" bounds="[800,100][1040,160]" />
    <node index="5" text="长文本&#10;第二行&#10;第三行" resource-id="com.mjif.datannotation:id/card_body" class="android.widget.TextView" package="com.mjif.datannotation" content-desc="" checkable="false" checked="false" clickable="false" enabled="true" focusable="false" focused="false" scrollable="true" long-clickable="false" password="false" selected="false" bounds="[40,1000][1040,2000]" />
  </node>
</hierarchy>"""


def self_test() -> int:
    failures = 0

    def expect(cond, msg):
        nonlocal failures
        if not cond:
            print("FAIL: " + msg)
            failures += 1

    tree = UiTree(SAMPLE_XML)
    expect(len(tree.nodes) == 7, "节点数 %d != 7" % len(tree.nodes))
    node = tree.find_one(rid_contains="tv_page_indicator")
    expect(node is not None and node.text == "第 1 / 28 题", "按 resource-id 查找")
    expect(parse_bounds(node.elem.get("bounds")) == (40, 100, 500, 160),
           "bounds 解析")
    expect(node.center == (270, 130), "center 计算 %r" % (node.center,))
    expect(node.width == 460 and node.height == 60, "宽高计算")
    expect(tree.find_one(contains="刚才") is not None, "contains 匹配")
    expect(tree.find_one(text="不存在") is None, "不存在文本返回 None")
    expect(tree.find_one(desc_contains="答案:是") is not None, "content-desc 匹配")
    expect(tree.find_one(enabled=False) is not None, "enabled=false 匹配")
    expect(len(tree.find(clickable=True)) == 2, "clickable 过滤")
    body = tree.find_one(rid_contains="card_body")
    expect(body.text.count("\n") == 2 and "长文本" in body.text,
           "XML 实体换行解码: %r" % body.text)
    expect(tree.find_one(scrollable=True) is body, "scrollable 过滤")
    # regex helpers
    expect(len(match_regex(tree.nodes, r"第 \d+ / 28 题")) == 1, "regex 匹配")
    # dump rendering must not crash and must include ids
    rendered = tree.dump()
    expect("tv_page_indicator" in rendered, "dump 渲染包含 resource-id")
    # malformed XML -> UiError, not crash
    try:
        UiTree("<hierarchy><node")
    except UiError:
        pass
    else:
        print("FAIL: 非法 XML 应抛 UiError")
        failures += 1
    # bad bounds
    try:
        parse_bounds("garbage")
    except UiError:
        pass
    else:
        print("FAIL: 非法 bounds 应抛 UiError")
        failures += 1
    # input_text rejects non-ASCII before touching a device
    ui = UiDevice.__new__(UiDevice)
    try:
        UiDevice.input_text(ui, "标注输出.csv")
    except UiError:
        pass
    else:
        print("FAIL: 中文 input_text 应抛 UiError")
        failures += 1

    if failures:
        print("ui self-test: FAIL (%d)" % failures)
        return 1
    print("ui self-test: PASS (XML 解析/查找/bounds/中心点/转义/regex/错误路径)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="adb + uiautomator UI driver")
    ap.add_argument("--self-test", action="store_true", help="无设备自测 XML 解析")
    ap.add_argument("--serial", help="adb 设备序列号（多设备时指定）")
    ap.add_argument("--dump", action="store_true", help="dump 当前界面并打印")
    ap.add_argument("--info", action="store_true", help="打印设备信息")
    ap.add_argument("--text", help="查找文本（配合 --dump-ui 使用）")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    try:
        ui = UiDevice(serial=args.serial)
        ui.wait_for_device()
        if args.info:
            print(ui.device_info())
        if args.dump or args.text:
            tree = ui.dump()
            if args.text:
                nodes = tree.find(contains=args.text)
                print("匹配 %d 个节点：" % len(nodes))
                for n in nodes:
                    print(" ", n)
            else:
                print(tree.dump(max_nodes=400))
        return 0
    except UiError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
