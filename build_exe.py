"""Build LiDu RoadPlan into a Windows installer.

Steps:
  1. Generate the app icon and installer artwork (installer/make_icons.py) if missing.
  2. PyInstaller  -> dist/LiDuRoadPlan/LiDuRoadPlan.exe  (portable folder build)
  3. Inno Setup   -> installer_output/李渡路政整治编制系统_安装包_v2.1.0.exe

Usage:
  python build_exe.py              # full build: exe + installer
  python build_exe.py --exe-only   # skip the installer step
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = (2, 1, 0, 0)
BUILD_DIR = ROOT / "build"

HIDDEN_IMPORTS = [
    "backend",
    "backend.server",
    "backend.db",
    "backend.calc_engine",
    "backend.atlas_data",
    "backend.deepseek_client",
    "backend.price_fetcher",
    "backend.doc_generator",
    "backend.secrets_store",
    "backend.standard_items",
    "backend.plan_importer",
    "psutil",
    # 内置窗口（WebView2）
    "webview",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    "clr",
    "clr_loader",
    "pythonnet",
    # 信息价 PDF / Excel 识别
    "pymupdf",
    "openpyxl",
    "xlrd",
]
# Not used by the app; dropping them keeps the installer small (~30 MB less).
EXCLUDES = ["numpy", "tkinter", "_tkinter", "unittest", "pydoc_data", "test"]


def write_version_file() -> Path:
    v = ".".join(str(x) for x in VERSION)
    BUILD_DIR.mkdir(exist_ok=True)
    path = BUILD_DIR / "version_info.txt"
    path.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={VERSION}, prodvers={VERSION}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('080404b0', [
      StringStruct('CompanyName', 'misslsf'),
      StringStruct('LegalCopyright', 'Copyright (C) 2026 misslsf'),
      StringStruct('FileDescription', '李渡街道农村公路整治方案智能编制系统'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'LiDuRoadPlan'),
      StringStruct('OriginalFilename', 'LiDuRoadPlan.exe'),
      StringStruct('ProductName', '李渡街道农村公路整治方案智能编制系统'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return path


def ensure_artwork() -> None:
    needed = [
        ROOT / "assets" / "app.ico",
        ROOT / "frontend" / "app_icon.png",
        ROOT / "installer" / "wizard_large.bmp",
        ROOT / "installer" / "wizard_small.bmp",
    ]
    if not all(p.exists() for p in needed):
        subprocess.run([sys.executable, str(ROOT / "installer" / "make_icons.py")], check=True)


def build_exe() -> None:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name", "LiDuRoadPlan",
        "--icon", str(ROOT / "assets" / "app.ico"),
        "--version-file", str(write_version_file()),
        "--workpath", str(BUILD_DIR / "pyinstaller"),
        "--specpath", str(BUILD_DIR),
        "--distpath", str(ROOT / "dist"),
        "--add-data", f"{ROOT / 'frontend'};frontend",
        "--add-data", f"{ROOT / 'assets'};assets",
        "--collect-all", "webview",
        "--collect-all", "clr_loader",
        "--collect-all", "pythonnet",
    ]
    for h in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", h]
    for e in EXCLUDES:
        cmd += ["--exclude-module", e]
    cmd.append(str(ROOT / "desktop_app.py"))
    print("Running PyInstaller ...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    print("EXE ready:", ROOT / "dist" / "LiDuRoadPlan" / "LiDuRoadPlan.exe")


def find_iscc() -> str | None:
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return shutil.which("ISCC")


def ensure_utf8_bom(path: Path) -> None:
    """Inno Setup reads scripts without a BOM as ANSI; Chinese text needs UTF-8 + BOM."""
    raw = path.read_bytes()
    if not raw.startswith(b"\xef\xbb\xbf"):
        path.write_bytes(b"\xef\xbb\xbf" + raw)


def build_installer() -> None:
    iscc = find_iscc()
    if not iscc:
        sys.exit("未找到 Inno Setup 6 (ISCC.exe)。请先安装：winget install JRSoftware.InnoSetup")
    for f in ("LiDuRoadPlan.iss", "ChineseSimplified.isl"):
        ensure_utf8_bom(ROOT / "installer" / f)
    print("Running Inno Setup ...")
    subprocess.run([iscc, "/Q", str(ROOT / "installer" / "LiDuRoadPlan.iss")], cwd=str(ROOT / "installer"), check=True)
    out = sorted((ROOT / "installer_output").glob("*.exe"), key=lambda p: p.stat().st_mtime)
    if out:
        size = out[-1].stat().st_size / 1024 / 1024
        print(f"\n安装包已生成: {out[-1]}  ({size:.1f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe-only", action="store_true", help="Only build the PyInstaller folder, no installer")
    args = ap.parse_args()
    ensure_artwork()
    build_exe()
    if not args.exe_only:
        build_installer()


if __name__ == "__main__":
    main()
