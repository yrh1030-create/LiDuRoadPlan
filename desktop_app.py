"""Windows Desktop Application Launcher for LiDu RoadPlan V2.0 (李渡街道农村公路整治方案智能编制系统).

V2.0 · 开发者 misslsf

Starts the local Python engine on 127.0.0.1 and shows the interface in the program's
own window (embedded Microsoft WebView2 via pywebview) — no external browser is opened.
If the WebView2 runtime is missing or fails to start, it falls back to an Edge/Chrome
"app mode" window so the software is still usable.

Installed-app behaviour:
- Only one copy runs at a time: launching again brings the existing window to the front.
- When packaged (no console), stdout/stderr go to <data_dir>/logs/app.log and fatal
  errors are shown in a message box.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

APP_TITLE = "李渡街道农村公路整治方案智能编制系统"
APP_VERSION = "2.1"
WINDOW_TITLE = f"{APP_TITLE} V{APP_VERSION}"
FROZEN = getattr(sys, "frozen", False)


def message_box(text: str, title: str = APP_TITLE, error: bool = True) -> None:
    if sys.platform != "win32":
        print(text, file=sys.stderr)
        return
    try:
        import ctypes

        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        pass


def setup_logging(data_dir: Path) -> None:
    """In a windowed build there is no console: send output to a log file."""
    if not FROZEN:
        return
    try:
        log_dir = data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "app.log"
        if log_file.exists() and log_file.stat().st_size > 2 * 1024 * 1024:
            log_file.replace(log_dir / "app.old.log")
        fh = open(log_file, "a", encoding="utf-8", buffering=1)
        sys.stdout = fh
        sys.stderr = fh
        print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动 V{APP_VERSION} =====")
    except Exception:
        pass


def screen_size_dip() -> tuple[int, int]:
    """Work-area size (screen minus taskbar) in DIPs (DPI-scaled units)."""
    sw, sh = 1920, 1040
    if sys.platform != "win32":
        return sw, sh
    try:
        import ctypes

        user32 = ctypes.windll.user32

        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

        rc = RECT()
        if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
            sw, sh = rc.r - rc.l, rc.b - rc.t
        try:
            # Values above are physical pixels only when the process is DPI aware.
            aware = user32.IsProcessDPIAware()
            scale = user32.GetDpiForSystem() / 96.0 if aware else 1.0
        except Exception:
            scale = 1.0
        if scale > 0:
            sw, sh = int(sw / scale), int(sh / scale)
    except Exception:
        pass
    return sw, sh


def window_geometry() -> tuple[int, int, int, int]:
    sw, sh = screen_size_dip()
    w = int(min(1680, sw * 0.94))
    h = int(min(1040, sh * 0.94))
    return w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2)


# ---------------------------------------------------------------- single instance
def _instance_file(data_dir: Path) -> Path:
    return data_dir / ".instance.json"


def _health_ok(url: str) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url + "api/health", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("ok") is True
    except Exception:
        return False


def find_running_instance(data_dir: Path) -> dict | None:
    f = _instance_file(data_dir)
    if not f.exists():
        return None
    try:
        info = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    url = info.get("url", "")
    return info if url and _health_ok(url) else None


def register_instance(data_dir: Path, url: str, mode: str) -> None:
    try:
        _instance_file(data_dir).write_text(
            json.dumps({"url": url, "pid": os.getpid(), "mode": mode}), encoding="utf-8"
        )
    except Exception:
        pass


def unregister_instance(data_dir: Path) -> None:
    try:
        f = _instance_file(data_dir)
        if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("pid") == os.getpid():
            f.unlink()
    except Exception:
        pass


def bring_window_to_front(title: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- embedded window (WebView2)
def run_embedded_window(url: str, data_dir: Path) -> bool:
    """Show the UI in our own window. Returns False if WebView2/pywebview is unavailable."""
    try:
        import webview
    except Exception as e:  # pragma: no cover - depends on the machine
        print(f"[窗口] pywebview 不可用：{e}")
        return False

    webview.settings["ALLOW_DOWNLOADS"] = True  # 备份/导出文件下载
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["SHOW_DEFAULT_MENUS"] = True  # 右键复制/粘贴

    w, h, _, _ = window_geometry()
    webview.create_window(
        WINDOW_TITLE,
        url,
        width=w,
        height=h,
        min_size=(1100, 680),
        text_select=True,
        confirm_close=False,
        background_color="#F4F6FA",
    )
    storage = data_dir / ".webview"
    storage.mkdir(parents=True, exist_ok=True)
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(storage), debug=False)
    except Exception as e:  # WebView2 runtime missing / failed to start
        print(f"[窗口] WebView2 启动失败：{e}")
        traceback.print_exc()
        return False
    return True


# ---------------------------------------------------------------- fallback: Edge/Chrome app window
def find_edge_or_chrome() -> str | None:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
        rf"{pf}\Microsoft\Edge\Application\msedge.exe",
        rf"{local}\Microsoft\Edge\Application\msedge.exe" if local else "",
        rf"{pf}\Google\Chrome\Application\chrome.exe",
        rf"{pf86}\Google\Chrome\Application\chrome.exe",
        rf"{local}\Google\Chrome\Application\chrome.exe" if local else "",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def open_browser_window(url: str, profile_dir: Path) -> subprocess.Popen | None:
    browser_exe = find_edge_or_chrome()
    if not browser_exe:
        webbrowser.open(url)
        return None
    profile_dir.mkdir(parents=True, exist_ok=True)
    w, h, x, y = window_geometry()
    cmd = [
        browser_exe,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={w},{h}",
        f"--window-position={x},{y}",
        "--proxy-bypass-list=127.0.0.1;localhost",
        "--disable-extensions",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-sync",
    ]
    return subprocess.Popen(cmd)


def wait_for_profile_windows(profile_dir: Path) -> None:
    try:
        import psutil
    except Exception:
        while True:
            time.sleep(1)
    marker = f"--user-data-dir={profile_dir}".lower()
    while True:
        alive = False
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                if (p.info["name"] or "").lower() in ("msedge.exe", "chrome.exe") and marker in " ".join(
                    p.info["cmdline"] or []
                ).lower():
                    alive = True
                    break
            except Exception:
                continue
        if not alive:
            return
        time.sleep(2)


def run_browser_fallback(url: str, profile_dir: Path) -> None:
    proc = open_browser_window(url, profile_dir)
    if proc is None:
        while True:  # default browser: cannot detect the tab closing
            time.sleep(1)
    started = time.time()
    proc.wait()
    if time.time() - started < 8:
        wait_for_profile_windows(profile_dir)


def resolve_data_dir(arg: str) -> Path:
    if arg:
        return Path(arg)
    from backend.server import resolve_paths

    return resolve_paths(None)[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="LiDu RoadPlan V2.0 Windows Desktop App")
    parser.add_argument("--port", type=int, default=0, help="Local port (0 = auto free port)")
    parser.add_argument("--no-browser", action="store_true", help="Run local backend server only")
    parser.add_argument("--browser", action="store_true", help="Use Edge/Chrome app window instead of the embedded window")
    parser.add_argument("--data-dir", type=str, default="", help="Custom data directory")
    args = parser.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(data_dir)
    profile_dir = data_dir / ".desktop_window_profile"

    # Already running? Bring its window to the front instead of starting a second engine.
    if not args.no_browser:
        running = find_running_instance(data_dir)
        if running:
            print(f"检测到已运行的实例：{running.get('url')}")
            if running.get("mode") == "browser":
                open_browser_window(running["url"], profile_dir)
            elif not bring_window_to_front(WINDOW_TITLE):
                message_box("软件已经在运行中，请在任务栏中切换到已打开的窗口。", error=False)
            return

    from backend.server import create_server

    httpd, ctx = create_server(host="127.0.0.1", port=args.port, data_dir=data_dir)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    print(f"[LiDu RoadPlan V{APP_VERSION}] 本地引擎已启动: {url}")
    print(f"[LiDu RoadPlan V{APP_VERSION}] 本地数据目录: {ctx.data_dir}")

    try:
        if args.no_browser:
            register_instance(data_dir, url, "server")
            while True:
                time.sleep(1)
        if not args.browser:
            register_instance(data_dir, url, "embedded")
            if run_embedded_window(url, data_dir):
                return
            print("[窗口] 改用 Edge 应用窗口模式")
        register_instance(data_dir, url, "browser")
        run_browser_fallback(url, profile_dir)
    except KeyboardInterrupt:
        pass
    finally:
        unregister_instance(data_dir)
        httpd.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        message_box("程序启动失败，请将以下信息发给技术支持：\n\n" + tb[-1500:])
        sys.exit(1)
