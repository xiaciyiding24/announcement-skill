#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill HTML -> PDF 转换脚本。

用 Playwright（系统 Python 3.11）把 HTML 文件转成 PDF。
用于分支 A 的"HTML 预览修改后导出 PDF"流程。

用法（用系统 Python 3.11，路径见 setup.sh 检测结果或环境变量 ANNOUNCEMENT_SYS_PY311）:
  python html_to_pdf.py --input <file.html> --output <file.pdf>

若 Playwright 未就绪，会提示备选方案（浏览器 Ctrl+P 打印 / LibreOffice）。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import resolve_sys_py311
SYS_PY = resolve_sys_py311()


def convert_with_playwright(input_html: str, output_pdf: str) -> bool:
    """用 Playwright 把 HTML 转 PDF。"""
    input_html = str(Path(input_html).resolve())
    output_pdf = str(Path(output_pdf).resolve())
    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)

    # v1.0.2 修复：路径通过 argv 传给内联脚本，并用 pathlib 生成 file:// URI，
    # 不再 f-string 插值进代码，避免路径含引号/反斜杠结尾/特殊字符时脚本被破坏。
    html_uri = Path(input_html).as_uri()

    # 内联 Python 脚本（通过 subprocess 调用系统 Python 3.11）
    inline_script = """
import sys
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("PLAYWRIGHT_NOT_INSTALLED")
    sys.exit(3)

html_uri = sys.argv[1]
pdf_path = sys.argv[2]

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html_uri, wait_until="networkidle", timeout=30000)
        page.pdf(
            path=pdf_path,
            format="A4",
            print_background=True,
            margin={"top": "20mm", "bottom": "20mm", "left": "20mm", "right": "20mm"},
        )
        browser.close()
    print("OK")
except Exception as e:
    print(f"ERROR: {e}")
    sys.exit(1)
"""

    try:
        r = subprocess.run(
            [SYS_PY, "-c", inline_script, html_uri, output_pdf],
            capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace",
        )
        if r.returncode == 0 and "OK" in r.stdout:
            size = Path(output_pdf).stat().st_size
            print(f"[html2pdf] ✓ PDF 已生成: {output_pdf} ({size} bytes)")
            return True
        elif r.returncode == 3 or "PLAYWRIGHT_NOT_INSTALLED" in r.stdout:
            print("[html2pdf] ✗ Playwright 未安装", file=sys.stderr)
            return False
        else:
            print(f"[html2pdf] ✗ 转换失败: {r.stdout} {r.stderr}", file=sys.stderr)
            # 检查是否是 chromium 未装
            if "Executable doesn't exist" in r.stdout + r.stderr:
                print("[html2pdf] 提示: 需要安装 chromium 二进制:", file=sys.stderr)
                print(f'  {SYS_PY} -m playwright install chromium', file=sys.stderr)
            return False
    except subprocess.TimeoutExpired:
        print("[html2pdf] ✗ 超时（60s）", file=sys.stderr)
        return False
    except Exception as e:
        print(f"[html2pdf] ✗ 异常: {e}", file=sys.stderr)
        return False


def convert_with_libreoffice(input_html: str, output_pdf: str) -> bool:
    """备选：用 LibreOffice 转 HTML -> PDF。"""
    soffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not soffice:
        candidates = [
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ]
        for c in candidates:
            if Path(c).exists():
                soffice = c
                break
    if not soffice:
        return False

    output_dir = str(Path(output_pdf).parent.resolve())
    input_abs = str(Path(input_html).resolve())
    try:
        subprocess.run(
            [soffice, "--headless", "--norestore", "--nologo",
             "--convert-to", "pdf", "--outdir", output_dir, input_abs],
            capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace",
        )
        expected = Path(output_dir) / (Path(input_html).stem + ".pdf")
        target = Path(output_pdf)
        if expected.exists():
            if str(expected) != str(target):
                shutil.move(str(expected), str(target))
            print(f"[html2pdf] ✓ PDF 已生成（LibreOffice）: {output_pdf}")
            return True
    except Exception as e:
        print(f"[html2pdf] LibreOffice 转换失败: {e}", file=sys.stderr)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="HTML -> PDF 转换（Playwright/LibreOffice）")
    parser.add_argument("--input", required=True, help="输入 HTML 文件路径")
    parser.add_argument("--output", required=True, help="输出 PDF 文件路径")
    args = parser.parse_args()

    if not Path(args.input).exists():
        print(f"[html2pdf] ✗ 输入文件不存在: {args.input}", file=sys.stderr)
        return 1

    # 1. 尝试 Playwright
    print("[html2pdf] 尝试 Playwright...")
    if convert_with_playwright(args.input, args.output):
        return 0

    # 2. 备选 LibreOffice
    print("[html2pdf] Playwright 不可用，尝试 LibreOffice...")
    if convert_with_libreoffice(args.input, args.output):
        return 0

    # 3. 全部失败
    print("[html2pdf] ✗ 自动转换失败。备选方案:", file=sys.stderr)
    print("  1. 在浏览器中打开 HTML，按 Ctrl+P 打印为 PDF", file=sys.stderr)
    print(f"  2. 安装 Playwright: {SYS_PY} -m pip install playwright && {SYS_PY} -m playwright install chromium", file=sys.stderr)
    print("  3. 安装 LibreOffice: winget install TheDocumentFoundation.LibreOffice", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
