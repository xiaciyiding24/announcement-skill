#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 公共路径解析。

集中提供 SKILL_DIR 与系统 Python 3.11 解释器路径，消除各脚本对绝对路径的硬编码，
使技能包可在任意目录、任意用户环境下移植。

- SKILL_DIR：本文件位于 <技能根>/scripts/_paths.py，parent.parent 即技能根目录。
- safe_name()/resolve_inside()：把外部输入（模板 id、机构名、zip 文件名）压成
  单个安全的目录/文件名片段，防止 `..` 逃逸与 Windows 保留名/非法字符。
- resolve_sys_py311()：解析带 fitz/paddleocr 的系统 Python 3.11，优先级：
    1. 环境变量 ANNOUNCEMENT_SYS_PY311
    2. LOCALAPPDATA 下的常见安装路径
    3. 回退到当前解释器 sys.executable
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# 禁止运行时生成 .pyc 缓存文件（降低技能包体积）
sys.dont_write_bytecode = True

# 技能根目录（scripts/ 的上一级）
SKILL_DIR: Path = Path(__file__).resolve().parent.parent

_WIN_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_name(name: object, fallback: str = "unnamed", max_len: int = 80) -> str:
    """把外部输入压成单个安全的路径片段。

    调用方把这些值直接拼进 library/crawled、templates 等目录（--institution、
    zip 文件名、模板 id），未过滤时 `..` 会写到目录外，CON/NUL 等 Windows 保留名
    和 `:` `*` 会让 mkdir 直接崩。
    """
    cleaned = _UNSAFE_CHARS.sub("_", str(name or "").strip()).strip(". ")
    if not cleaned:
        return fallback
    # Windows 保留名带扩展名同样成立：CON.txt 打开的是控制台设备而非文件，
    # 所以按首段（第一个点之前）判断，而不是整个文件名。
    if Path(cleaned).stem.upper() in _WIN_RESERVED:
        cleaned = "_" + cleaned
    return cleaned[:max_len]


def resolve_inside(base: Path, name: object, fallback: str = "unnamed") -> Path:
    """在 base 目录内解析 name，保证结果不会逃逸出 base。"""
    target = (base / safe_name(name, fallback)).resolve()
    root = base.resolve()
    if target != root and root not in target.parents:
        return root / safe_name(name, fallback)
    return target


def resolve_sys_py311() -> str:
    """解析系统 Python 3.11 解释器路径（带 fitz/paddleocr 的全栈 Python）。"""
    # 1. 环境变量显式指定
    env_py = os.environ.get("ANNOUNCEMENT_SYS_PY311")
    if env_py and Path(env_py).exists():
        return env_py
    # 2. 常见安装路径探测
    candidates: list[Path] = []
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        candidates.append(Path(localappdata) / "Programs" / "Python" / "Python311" / "python.exe")
    candidates.append(Path(r"C:\Python311\python.exe"))
    for c in candidates:
        if c.exists():
            return str(c)
    # 3. 回退当前解释器（默认 python 可能也带这些库）
    return sys.executable
