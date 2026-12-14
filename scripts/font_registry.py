#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""字体检测与回退注册表。

检测系统可用字体，对缺失字体按回退链替换，结果写入 font-registry.json。
其他脚本（generate_docx.js 等）读取该 JSON 解析实际字体名。

用法:
  python font_registry.py                    # 检测并更新 font-registry.json
  python font_registry.py --resolve FangSong # 查询某字体的实际回退结果
  python font_registry.py --list             # 列出所有可用字体
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR
REGISTRY_PATH = SKILL_DIR / "fonts" / "font-registry.json"

# 字体回退链定义（按优先级降序）
FONT_FALLBACK_CHAINS: dict[str, list[str]] = {
    # 核心中文字体
    "SimSun": ["SimSun", "STSong", "NSimSun", "宋体", "Noto Serif SC", "Source Han Serif SC"],
    "SimHei": ["SimHei", "Microsoft YaHei", "黑体", "Noto Sans SC", "Source Han Sans SC"],
    "FangSong": ["FangSong", "STFangsong", "仿宋", "仿宋_GB2312", "FZFangSong", "SimSun"],
    "KaiTi": ["KaiTi", "STKaiti", "楷体", "楷体_GB2312", "SimSun"],
    "Microsoft YaHei": ["Microsoft YaHei", "微软雅黑", "SimHei", "SimSun"],
    # 红头公文专用
    "STXiaoBiaoSong": ["STXiaoBiaoSong", "方正小标宋简体", "FZXiaoBiaoSong-S13", "方正小标宋_GBK", "STSong", "Noto Serif SC", "SimSun"],
    "FZFangSong": ["FZFangSong", "FangSong", "STFangsong", "SimSun"],
    # 辅助中文字体
    "STZhongsong": ["STZhongsong", "华文中宋", "SimSun"],
    "STKaiti": ["STKaiti", "华文楷体", "KaiTi", "SimSun"],
    "STXingkai": ["STXingkai", "华文行楷", "KaiTi", "SimSun"],
    "YouYuan": ["YouYuan", "幼圆", "SimSun"],
    "LiSu": ["LiSu", "隶书", "SimHei"],
    # 西文字体
    "Times New Roman": ["Times New Roman", "Cambria", "Georgia", "serif"],
    "Arial": ["Arial", "Calibri", "Helvetica", "sans-serif"],
    "Calibri": ["Calibri", "Arial", "sans-serif"],
    "Cambria": ["Cambria", "Times New Roman", "serif"],
    "Georgia": ["Georgia", "Times New Roman", "serif"],
    "Garamond": ["Garamond", "Times New Roman", "serif"],
}


def _normalize(name: str) -> str:
    """归一化字体名用于匹配（小写+去空格）。"""
    return re.sub(r"[\s_-]", "", name).lower()


def scan_system_fonts() -> set[str]:
    """扫描系统字体目录，返回可用字体名集合（归一化）。

    v1.0.1 修复：不再把完整文件 stem（如 "8514fix"）当作字体名加入，
    只加入从 name_map 中识别到的标准字体名。--list 输出因此清爽。
    """
    font_dirs: list[Path] = []
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        font_dirs.append(Path(windir) / "Fonts")
        font_dirs.append(Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts")
    else:
        for d in ["/usr/share/fonts", "/usr/local/share/fonts", str(Path.home() / ".fonts")]:
            font_dirs.append(Path(d))

    # skill 自带字体目录（含子目录），即使未安装到系统也视为可用
    local_fonts_dir = SKILL_DIR / "fonts"

    available: set[str] = set()

    def _iter_font_files(d: Path, recursive: bool = False):
        if not d.exists():
            return
        files = d.rglob("*") if recursive else d.iterdir()
        for f in files:
            if f.is_file() and f.suffix.lower() in {".ttf", ".otf", ".ttc", ".fon"}:
                yield f

    scan_targets = [(d, False) for d in font_dirs] + [(local_fonts_dir, True)]
    for d, recursive in scan_targets:
        for f in _iter_font_files(d, recursive):
            stem = f.stem.lower()
            # 常见 Windows 字体文件名映射（修复 garabond typo）
            name_map = {
                "simsun": "simsun", "nsimsun": "nsimsun",
                "simhei": "simhei", "simfang": "fangsong", "fangsong": "fangsong",
                "simkai": "kaiti", "kaiti": "kaiti",
                "msyh": "microsoftyahei", "msyhbd": "microsoftyahei",
                "stxingkai": "stxingkai", "stxingka": "stxingkai", "stkaiti": "stkaiti",
                "stzhongs": "stzhongsong",
                "stfangso": "stfangsong",
                "stsong": "stsong",
                "stxihei": "stxihei",
                "stxinwei": "stxinwei",
                "youyuan": "youyuan", "simyou": "youyuan",
                "lisu": "lisu", "simli": "lisu",
                "times": "timesnewroman",
                "arial": "arial",
                "calibri": "calibri",
                "cambria": "cambria",
                "georgia": "georgia",
                "garamond": "garamond", "garamnd": "garamond",
                # 开源字体（文件可能命名为 NotoSerifSC-Regular 等，归一化后含 key 即可命中）
                "notoserifsc": "notoserifsc",
                "notosanssc": "notosanssc",
                "sourcehanserifsc": "sourcehanserifsc",
                "sourcehansanssc": "sourcehansanssc",
            }
            for key, val in name_map.items():
                if key in stem:
                    available.add(val)
    return available


def _canonical_name(requested: str) -> str:
    """把别名（含中文别名，如"微软雅黑"/"宋体"）归一化到回退链主键。"""
    if requested in FONT_FALLBACK_CHAINS:
        return requested
    for key, chain in FONT_FALLBACK_CHAINS.items():
        if requested in chain:
            return key
    return requested


def _has_cjk(text: str) -> bool:
    """判断是否含 CJK 字符。"""
    return any("一" <= ch <= "鿿" for ch in text)


def resolve_font(requested: str, available: set[str]) -> tuple[str, bool]:
    """按回退链解析字体，返回 (实际字体名, 是否原始可用)。

    v1.0.1 修复：兜底逻辑扩展，对所有中文字体（CN_FONTS）回退到 SimSun，
    对所有西文字体（EN_FONTS）回退到 Arial，避免 "Microsoft YaHei"
    这种纯中文名匹配不到任何中文关键词被错误回退到 Arial。
    v1.0.2 修复：先把中文别名（"微软雅黑"/"宋体"/"仿宋"等）归一化到链主键，
    且含 CJK 字符的未知字体名一律按中文兜底 SimSun，不再误回退 Arial。
    """
    canonical = _canonical_name(requested)
    chain = FONT_FALLBACK_CHAINS.get(canonical, [requested])
    for candidate in chain:
        if _normalize(candidate) in available:
            return candidate, (candidate == requested)
    # 兜底：根据字体名判断中英文
    cn_fonts = set(FONT_FALLBACK_CHAINS.keys()) - {
        "Times New Roman", "Arial", "Calibri", "Cambria", "Georgia", "Garamond",
    }
    if canonical in cn_fonts or _has_cjk(requested):
        # 中文字体兜底到 SimSun（多数 Windows 系统都有）
        return "SimSun", False
    return "Arial", False


def build_registry() -> dict:
    """构建完整字体注册表。"""
    available = scan_system_fonts()
    registry: dict[str, dict] = {}
    for requested in FONT_FALLBACK_CHAINS:
        actual, is_original = resolve_font(requested, available)
        registry[requested] = {
            "requested": requested,
            "actual": actual,
            "available": is_original,
            "fallback_chain": FONT_FALLBACK_CHAINS[requested],
        }
    return {
        "scan_info": {
            "platform": sys.platform,
            "available_count": len(available),
            "available_normalized": sorted(available),
        },
        "fonts": registry,
        "matplotlib_default": _pick_matplotlib_font(registry),
    }


def _pick_matplotlib_font(registry: dict) -> str:
    """为 matplotlib 选一个可用的中文字体。"""
    for pref in ["SimHei", "Microsoft YaHei", "SimSun", "KaiTi"]:
        if registry.get(pref, {}).get("available"):
            return pref
    return "SimHei"  # 兜底（即使不可用，matplotlib 也会回退）


def save_registry(registry: dict) -> None:
    """保存注册表到 JSON。"""
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(registry, f, ensure_ascii=False, indent=2)


def load_registry() -> dict:
    """加载已保存的注册表；平台不符或文件损坏时重新扫描。

    注册表随包分发，可能是另一台机器（或另一操作系统）的扫描快照。直接复用会把
    别人机器上存在的字体当成当前机器可用，docx 里就写进了本地没有的字体名。
    """
    if REGISTRY_PATH.exists():
        try:
            reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reg = None
        info = reg.get("scan_info", {}) if isinstance(reg, dict) else {}
        if isinstance(reg, dict) and reg.get("fonts") and info.get("platform") == sys.platform:
            return reg
    reg = build_registry()
    try:
        save_registry(reg)
    except OSError:
        pass
    return reg


def resolve_for_docx(requested: str) -> dict:
    """返回 docx-js 可用的字体配置 {cn, en}。

    先经 _canonical_name 归一化别名：直接拿"仿宋""微软雅黑"这类中文别名查
    fonts 表会落空，随后按"请求名是否在 cn_fonts"判断中英文，别名不在集合里
    就被当成西文字体，返回 {"cn": "SimSun", "en": "仿宋"} 这种倒置配置。
    """
    canonical = _canonical_name(requested)
    reg = load_registry()
    info = reg["fonts"].get(canonical)
    cn_fonts = set(FONT_FALLBACK_CHAINS.keys()) - {
        "Times New Roman", "Arial", "Calibri", "Cambria", "Georgia", "Garamond"
    }
    is_cn = canonical in cn_fonts or _has_cjk(requested)
    if info is None:
        # 未知字体名不在回退链里：仍走一遍系统扫描，避免把不存在的字体写进 docx
        available = set(reg.get("scan_info", {}).get("available_normalized", []))
        actual, _ = resolve_font(requested, available)
    else:
        actual = info["actual"]
    if is_cn:
        return {"cn": actual, "en": "Times New Roman"}
    return {"cn": "SimSun", "en": actual}


def main() -> int:
    parser = argparse.ArgumentParser(description="字体检测与回退注册表")
    parser.add_argument("--resolve", help="查询某字体的实际回退结果")
    parser.add_argument("--list", action="store_true", help="列出所有可用字体")
    parser.add_argument("--json", action="store_true", help="输出完整注册表 JSON")
    args = parser.parse_args()

    if args.list:
        available = scan_system_fonts()
        print("\n".join(sorted(available)))
        return 0

    if args.resolve:
        reg = load_registry()
        info = reg["fonts"].get(args.resolve)
        if info:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(f"字体 {args.resolve} 不在注册表中")
        return 0

    # 默认：重建注册表
    registry = build_registry()
    save_registry(registry)

    if args.json:
        print(json.dumps(registry, ensure_ascii=False, indent=2))
    else:
        print(f"字体注册表已更新: {REGISTRY_PATH}")
        print(f"系统可用字体数: {len(registry['scan_info']['available_normalized'])}")
        print(f"matplotlib 默认字体: {registry['matplotlib_default']}")
        print("\n字体回退情况:")
        for req, info in registry["fonts"].items():
            status = "✓" if info["available"] else f"→ {info['actual']}"
            print(f"  {req:25s} {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - 扫描报告用 print：脚本型 CLI，无日志设施，宿主读 stdout。
# - 注释聚焦跨机器快照与回退链的坑（为什么按平台重建、为什么未知字体还要查一次系统）。
