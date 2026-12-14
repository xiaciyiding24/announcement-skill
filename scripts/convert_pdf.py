#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill Word -> PDF 转换脚本。

用 LibreOffice headless 模式将 .docx 转换为 .pdf。

用法:
  python convert_pdf.py --input <input.docx> --output <output.pdf>

若 LibreOffice 未安装，会输出清晰的安装指引并退出。
"""
from __future__ import annotations

import argparse
import os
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


def find_libreoffice() -> str | None:
    """检测 LibreOffice 可执行文件路径。"""
    # 1. PATH 中查找
    for name in ["libreoffice", "soffice", "soffice.exe"]:
        p = shutil.which(name)
        if p:
            return p
    # 2. Windows 常见安装路径
    if sys.platform == "win32":
        candidates = [
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ]
        for c in candidates:
            if Path(c).exists():
                return c
    return None


def convert_with_libreoffice(input_path: str, output_path: str, soffice: str) -> bool:
    """用 LibreOffice headless 转 PDF。返回是否成功。"""
    input_path = os.path.abspath(input_path)
    output_path = os.path.abspath(output_path)
    output_dir = os.path.dirname(output_path) or "."
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    # LibreOffice 转换会以原文件名生成 PDF，需后处理重命名
    cmd = [
        soffice,
        "--headless",
        "--norestore",
        "--nologo",
        "--convert-to", "pdf",
        "--outdir", output_dir,
        input_path,
    ]
    print(f"[convert_pdf] 执行: {' '.join(cmd)}")
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0:
            print(f"[convert_pdf] ✗ LibreOffice 返回码 {r.returncode}")
            if r.stderr:
                print(f"[convert_pdf] stderr: {r.stderr}")
            return False

        # LibreOffice 输出文件名 = 原文件名 + .pdf（在同一目录）
        expected_name = Path(input_path).stem + ".pdf"
        expected_path = Path(output_dir) / expected_name
        if str(expected_path) != output_path:
            if expected_path.exists():
                shutil.move(str(expected_path), output_path)
                print(f"[convert_pdf] 重命名: {expected_path} -> {output_path}")
            else:
                print(f"[convert_pdf] ✗ 预期输出 {expected_path} 不存在")
                return False

        if Path(output_path).exists():
            size = Path(output_path).stat().st_size
            print(f"[convert_pdf] ✓ PDF 已生成: {output_path} ({size} bytes)")
            return True
        else:
            print(f"[convert_pdf] ✗ 输出文件不存在: {output_path}")
            return False

    except subprocess.TimeoutExpired:
        print("[convert_pdf] ✗ LibreOffice 转换超时（120s）")
        return False
    except Exception as e:
        print(f"[convert_pdf] ✗ 异常: {e}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Word -> PDF 转换（LibreOffice headless）")
    parser.add_argument("--input", required=True, help="输入 .docx 文件路径")
    parser.add_argument("--output", required=True, help="输出 .pdf 文件路径")
    args = parser.parse_args()

    if not Path(args.input).exists():
        print(f"[convert_pdf] ✗ 输入文件不存在: {args.input}", file=sys.stderr)
        return 1

    soffice = find_libreoffice()
    if not soffice:
        print("[convert_pdf] ✗ LibreOffice 未检测到，Word -> PDF 转换不可用。", file=sys.stderr)
        print("", file=sys.stderr)
        print("安装指引:", file=sys.stderr)
        print("  Windows: 从 https://www.libreoffice.org/download/ 下载安装", file=sys.stderr)
        print("  或用 winget: winget install TheDocumentFoundation.LibreOffice", file=sys.stderr)
        print("  或用 choco: choco install libreoffice-fresh", file=sys.stderr)
        print("", file=sys.stderr)
        print("备选方案:", file=sys.stderr)
        print("  1. 用 Word 打开 .docx 后另存为 PDF", file=sys.stderr)
        print("  2. 用在线转换工具（注意隐私）", file=sys.stderr)
        print("  3. 安装 docx2pdf (pip install docx2pdf) 但需本机装 Word", file=sys.stderr)
        return 2

    print(f"[convert_pdf] LibreOffice: {soffice}")
    success = convert_with_libreoffice(args.input, args.output, soffice)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
