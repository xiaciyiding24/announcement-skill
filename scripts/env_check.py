#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 环境检测脚本。

检测项：
- 双 Python 路径（默认 hermes python + 系统 Python 3.11）
- 中英文字体（SimSun/SimHei/FangSong/KaiTi/Microsoft YaHei/STXiaoBiaoSong/Times New Roman/Arial）
- LibreOffice（Word->PDF 转换）
- Tesseract（OCR，仅英文）
- PaddleOCR（中文 OCR 主力）
- PyMuPDF(fitz) / pdfplumber（PDF 解析）
- Node + docx npm 包（Word 生成）
- opencli / kimi-webbridge（公告搜索/抓取）
- 可选增强环境变量：MX_APIKEY / OPENAI_API_KEY（核心功能均不依赖 Key）

输出 JSON 报告到 stdout，供 SKILL.md Step 0 读取决策。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# 复用 font_registry 的扫描逻辑（env_check 从 scripts/ 直接运行，sys.path 已含脚本目录）
try:
    from font_registry import scan_system_fonts, FONT_FALLBACK_CHAINS, _normalize
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from font_registry import scan_system_fonts, FONT_FALLBACK_CHAINS, _normalize

from _paths import SKILL_DIR, resolve_sys_py311

# Windows 下强制 UTF-8 输出，避免中文乱码
if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

# 使用 _paths.py 集中解析系统 Python 3.11 路径，避免重复代码
DEFAULT_PY = sys.executable  # 当前 python

# 字体注册表（名称 -> Windows 注册表/文件名）
FONT_NAMES = [
    "SimSun", "SimHei", "FangSong", "KaiTi",
    "Microsoft YaHei", "STXiaoBiaoSong", "STZhongsong",
    "STKaiti", "STXingkai", "YouYuan", "LiSu",
    "Times New Roman", "Arial", "Calibri", "Cambria",
    "Georgia", "Garamond",
]


def find_python() -> tuple[str | None, str | None]:
    """返回 (默认 python 路径, 系统 Python 3.11 路径)。"""
    default_py = DEFAULT_PY if Path(DEFAULT_PY).exists() else shutil.which("python")
    sys_py = resolve_sys_py311()
    if not Path(sys_py).exists():
        sys_py = None
    return default_py, sys_py


def check_py_deps(python_exe: str, deps: list[str]) -> dict[str, bool]:
    """检测指定 python 是否能 import 给定依赖。"""
    if not python_exe or not Path(python_exe).exists():
        return {d: False for d in deps}
    results = {}
    for dep in deps:
        try:
            # 用 -c 静默检测，stderr 重定向避免噪声
            r = subprocess.run(
                [python_exe, "-c", f"import {dep}; print('OK')"],
                capture_output=True, text=True, timeout=15,
                encoding="utf-8", errors="replace",
            )
            results[dep] = (r.returncode == 0 and "OK" in r.stdout)
        except Exception:
            results[dep] = False
    return results


def check_fonts() -> dict[str, bool]:
    """检测字体是否可用（复用 font_registry 的扫描与归一化逻辑）。

    v1.0.3 修复：旧实现用"字体全名小写去空格"匹配文件 stem，
    导致 msyh.ttc/simfang.ttf/STZHONGS.TTF 等真实存在的字体全部误报缺失。
    现改为用 scan_system_fonts() 的识别结果判断：字体名归一化后（或其
    回退链主键归一化后）出现在扫描结果中即为可用。
    """
    available = scan_system_fonts()
    results: dict[str, bool] = {}
    for fn in FONT_NAMES:
        key = _normalize(fn)
        ok = key in available
        if not ok:
            # 查回退链主键（字体名可能是链中别名而非主键）
            for chain_key, chain in FONT_FALLBACK_CHAINS.items():
                if fn == chain_key or fn in chain:
                    if _normalize(chain_key) in available:
                        ok = True
                    break
        results[fn] = ok
    return results


def check_executable(name: str) -> str | None:
    """检测可执行文件路径。"""
    p = shutil.which(name)
    return p if p else None


def check_libreoffice() -> str | None:
    """检测 LibreOffice。"""
    for name in ["libreoffice", "soffice"]:
        p = shutil.which(name)
        if p:
            return p
    # Windows 常见安装路径
    for path in [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]:
        if Path(path).exists():
            return path
    return None


def check_tesseract() -> tuple[str | None, list[str]]:
    """检测 Tesseract 及其语言包。返回 (路径, 已装语言列表)。"""
    default_path = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    p = shutil.which("tesseract") or (default_path if Path(default_path).exists() else None)
    langs = []
    if p:
        try:
            r = subprocess.run(
                [p, "--list-langs"],
                capture_output=True, text=True, timeout=10,
                encoding="utf-8", errors="replace",
            )
            if r.returncode == 0:
                # 输出形如: List of available languages...\neng\nosd\nchi_sim\n
                langs = [l.strip() for l in r.stdout.splitlines() if l.strip() and not l.startswith("List")]
        except Exception:
            pass
    return p, langs


def check_node_docx() -> bool:
    """检测 Node 是否能 require('docx')。

    v1.0.2 修复：显式指定 cwd 为 skill 根目录，避免 npm 包装在 skill
    目录 node_modules 时，从其他工作目录启动误报缺失。
    """
    node = shutil.which("node") or shutil.which("node.exe")
    if not node:
        return False
    try:
        r = subprocess.run(
            [node, "-e", "require('docx'); console.log('OK')"],
            capture_output=True, text=True, timeout=10,
            encoding="utf-8", errors="replace",
            cwd=str(Path(__file__).resolve().parent.parent),
        )
        return r.returncode == 0 and "OK" in r.stdout
    except Exception:
        return False


def check_env_vars() -> dict[str, bool]:
    """检测可选增强环境变量；任何 Key 都不是核心功能的前置条件。"""
    return {
        "MX_APIKEY": bool(os.environ.get("MX_APIKEY")),
        "OPENAI_API_KEY": bool(os.environ.get("OPENAI_API_KEY")),
    }


def main() -> int:
    default_py, sys_py = find_python()

    # 默认 python 依赖
    default_deps = check_py_deps(default_py or "", [
        "requests", "bs4", "lxml", "httpx", "openpyxl",
        "docx", "PIL",
    ])
    # 系统 Python 3.11 依赖（OCR/PDF 解析全栈）
    sys_deps = check_py_deps(sys_py or "", [
        "fitz", "pdfplumber", "paddleocr", "pytesseract",
        "playwright", "PIL",
    ])

    fonts = check_fonts()
    libreoffice = check_libreoffice()
    tesseract_path, tesseract_langs = check_tesseract()
    node_docx = check_node_docx()
    opencli = check_executable("opencli")
    env_vars = check_env_vars()

    # 检测 kimi-webbridge daemon
    kimi_running = False
    try:
        import urllib.request
        urllib.request.urlopen("http://127.0.0.1:10086/health", timeout=2)
        kimi_running = True
    except Exception:
        pass

    report = {
        "skill_dir": str(SKILL_DIR),
        "python": {
            "default": {
                "path": default_py,
                "version": sys.version.split()[0] if default_py == DEFAULT_PY else None,
                "deps": default_deps,
            },
            "system_py311": {
                "path": sys_py,
                "deps": sys_deps,
            },
        },
        "fonts": fonts,
        "tools": {
            "libreoffice": libreoffice,
            "tesseract": {"path": tesseract_path, "langs": tesseract_langs},
            "node_docx": node_docx,
            "opencli": opencli,
            "kimi_webbridge_daemon": kimi_running,
        },
        "env_vars": env_vars,
        "optional_enhancements": {
            "mxsearch": env_vars["MX_APIKEY"],
            "gpt_vision_ocr": env_vars["OPENAI_API_KEY"],
        },
        "branches_ready": {
            "A_generate": bool(default_py and node_docx),  # Word 生成仅需 Node docx，PDF 为可选后处理
            "A_pdf_export": bool(default_py and node_docx and libreoffice),  # PDF 导出额外需要 LibreOffice
            "B_search": bool(default_py),  # cninfo 静态源只需 requests，opencli/MX_APIKEY 为增强项见 notes
            "C_parse": bool(sys_py and sys_deps.get("fitz", False)),
            "D_manage": bool(default_py),
        },
        "notes": [],
    }

    # 关键警告
    if not opencli:
        report["notes"].append("opencli 未安装；公告搜索仍可使用免 Key 的 cninfo 静态源。安装 opencli 可扩展公开源覆盖")
    if not env_vars["MX_APIKEY"]:
        report["notes"].append("MX_APIKEY 未配置，仅跳过可选 mx-search；核心搜索、生成、解析和管理功能不受影响")
    if not env_vars["OPENAI_API_KEY"]:
        report["notes"].append("OPENAI_API_KEY 未配置，仅跳过可选 GPT vision；本地 PaddleOCR/PDF 解析不受影响")
    if not node_docx:
        report["notes"].append("Node 'docx' 包未安装，分支 A 无法生成 Word。请运行: npm install -g docx 或在 skill 目录 npm install docx")
    if not libreoffice:
        report["notes"].append("LibreOffice 未检测到，Word->PDF 转换不可用（A_pdf_export 未就绪）。Word 生成不受影响")
    if sys_py and not sys_deps.get("fitz", False):
        report["notes"].append("系统 Python 3.11 缺 PyMuPDF(fitz)，分支 C PDF 解析受限。运行: <sys_py> -m pip install PyMuPDF")
    if sys_py and not sys_deps.get("paddleocr", False):
        report["notes"].append("系统 Python 3.11 缺 paddleocr，中文 OCR 不可用。运行: <sys_py> -m pip install paddleocr")
    if tesseract_path and "chi_sim" not in tesseract_langs:
        report["notes"].append("Tesseract 无 chi_sim 语言包，中文 OCR 用 PaddleOCR 代替（tesseract 仅英文兜底）")
    missing_fonts = [f for f, ok in fonts.items() if not ok]
    if missing_fonts:
        report["notes"].append(f"缺失字体: {', '.join(missing_fonts)}（font_registry.py 会自动回退到近义字体）")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
