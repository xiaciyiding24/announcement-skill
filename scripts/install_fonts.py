#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 字体管理脚本。

用法:
  python install_fonts.py --list               # 列出 fonts/ 下字体文件
  python install_fonts.py --download           # 下载开源字体到 fonts/open/
  python install_fonts.py --install [路径]     # 安装字体到 Windows 用户字体目录（缺省=fonts/）

--install 为用户级安装（%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts + HKCU 注册表），
无需管理员权限。安装成功后自动刷新 font-registry.json。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
LOCAL_FONTS_DIR = SKILL_DIR / "fonts"
OPEN_FONTS_DIR = LOCAL_FONTS_DIR / "open"

FONT_EXTS = {".ttf", ".otf", ".ttc"}

# 开源字体下载清单（SIL OFL 许可），已验证 200 可达
DOWNLOAD_FONTS = [
    (
        "NotoSansSC[wght].ttf",
        "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf",
    ),
    (
        "NotoSerifSC[wght].ttf",
        "https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf",
    ),
]

DOWNLOAD_TIMEOUT = 60


def _iter_local_fonts(base: Path) -> list[Path]:
    """递归列出目录下所有字体文件。"""
    if not base.exists():
        return []
    return sorted(
        f for f in base.rglob("*")
        if f.is_file() and f.suffix.lower() in FONT_EXTS
    )


def _user_fonts_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Microsoft" / "Windows" / "Fonts"


def _system_font_dirs() -> list[Path]:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    return [Path(windir) / "Fonts", _user_fonts_dir()]


def _is_installed(filename: str) -> bool:
    """判断同名文件是否已存在于系统/用户字体目录。"""
    return any((d / filename).exists() for d in _system_font_dirs())


def _fmt_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def cmd_list() -> int:
    fonts = _iter_local_fonts(LOCAL_FONTS_DIR)
    if not fonts:
        print(f"{LOCAL_FONTS_DIR} 下暂无字体文件（可先运行 --download 下载开源字体）")
        return 0
    print(f"{'文件名':40s} {'大小':>10s}  已安装到系统")
    print("-" * 62)
    for f in fonts:
        rel = f.relative_to(LOCAL_FONTS_DIR)
        installed = "是" if _is_installed(f.name) else "否"
        print(f"{str(rel):40s} {_fmt_size(f.stat().st_size):>10s}  {installed}")
    return 0


def _fetch(url: str) -> bytes:
    """下载 URL 内容。优先 urllib；失败时回退 curl 子进程。

    某些网络环境下 Python 的 TLS 握手会被中断（urllib/requests 均失败），
    而 Windows 10+ 自带的 curl.exe 使用 schannel 可正常下载。
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        curl = shutil.which("curl")
        if not curl:
            raise
        print(f"       urllib 失败（{e}），改用 curl 重试...")
        r = subprocess.run(
            [curl, "-sSL", "-o", "-", "--max-time", str(DOWNLOAD_TIMEOUT * 2), url],
            capture_output=True, timeout=DOWNLOAD_TIMEOUT * 2 + 10,
        )
        if r.returncode != 0 or not r.stdout:
            raise IOError(f"curl 下载失败（exit {r.returncode}）")
        return r.stdout


def cmd_download() -> int:
    OPEN_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    ok_count = 0
    fail_count = 0
    for filename, url in DOWNLOAD_FONTS:
        dest = OPEN_FONTS_DIR / filename
        if dest.exists():
            print(f"[跳过] {filename} 已存在: {dest}")
            ok_count += 1
            continue
        print(f"[下载] {filename} ...")
        try:
            data = _fetch(url)
            if len(data) < 1024:
                raise IOError(f"下载内容过小（{len(data)} 字节），疑似错误页")
            dest.write_bytes(data)
            print(f"[成功] {filename} ({_fmt_size(len(data))}) -> {dest}")
            ok_count += 1
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            fail_count += 1
            print(f"[失败] {filename}: 网络不可达或下载错误（{e}）", file=sys.stderr)
            print("       请检查网络后重试，或手动从 fonts.google.com 下载放入 fonts/open/", file=sys.stderr)
    print(f"\n下载完成: 成功 {ok_count}，失败 {fail_count}")
    return 0 if fail_count == 0 else 1


def _register_font_winreg(display_name: str, font_path: Path) -> None:
    """写 HKCU 注册表注册用户级字体（免管理员）。"""
    import winreg

    key_path = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"
    value_name = f"{display_name} (TrueType)"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, str(font_path))


def _refresh_registry() -> None:
    """安装后刷新 font-registry.json。"""
    try:
        r = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "font_registry.py")],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            print("[刷新] font-registry.json 已更新")
        else:
            print(f"[警告] font_registry.py 刷新失败: {r.stderr.strip()}", file=sys.stderr)
    except Exception as e:
        print(f"[警告] 刷新 font-registry.json 失败: {e}", file=sys.stderr)


def cmd_install(src: Path) -> int:
    if sys.platform != "win32":
        print("当前仅支持 Windows 平台的用户级字体安装。", file=sys.stderr)
        return 1
    if not src.exists():
        print(f"路径不存在: {src}", file=sys.stderr)
        return 1
    fonts = _iter_local_fonts(src) if src.is_dir() else ([src] if src.suffix.lower() in FONT_EXTS else [])
    if not fonts:
        print(f"{src} 下未找到 .ttf/.otf/.ttc 字体文件", file=sys.stderr)
        return 1

    user_dir = _user_fonts_dir()
    user_dir.mkdir(parents=True, exist_ok=True)

    ok_count = 0
    fail_count = 0
    for f in fonts:
        dest = user_dir / f.name
        display_name = f.stem
        try:
            if dest.exists():
                print(f"[跳过] {f.name} 已安装")
            else:
                shutil.copy2(f, dest)
                print(f"[复制] {f.name} -> {dest}")
            _register_font_winreg(display_name, dest)
            print(f"[注册] {display_name} (TrueType)")
            ok_count += 1
        except OSError as e:
            fail_count += 1
            print(f"[失败] {f.name}: {e}", file=sys.stderr)

    print(f"\n安装完成: 成功 {ok_count}，失败 {fail_count}")
    if ok_count > 0:
        _refresh_registry()
    return 0 if fail_count == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="announcement-skill 字体管理（下载/安装/列出）")
    parser.add_argument("--list", action="store_true", help="列出 fonts/ 下字体文件")
    parser.add_argument("--download", action="store_true", help="下载开源字体到 fonts/open/")
    parser.add_argument(
        "--install",
        nargs="?",
        const=str(LOCAL_FONTS_DIR),
        metavar="路径",
        help="安装字体到 Windows 用户字体目录（缺省=fonts/，递归）",
    )
    args = parser.parse_args()

    if args.list:
        return cmd_list()
    if args.download:
        return cmd_download()
    if args.install is not None:
        return cmd_install(Path(args.install))

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
