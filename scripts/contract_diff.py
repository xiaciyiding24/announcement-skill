#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合同条款对比脚本。

对两份合同进行条款对比分析，识别差异和风险变化。

用法:
  python contract_diff.py --file1 <合同1.md> --file2 <合同2.md>
  python contract_diff.py --file1 <合同1.md> --file2 <合同2.md> --output <report.json>

输出: 对比分析报告 JSON 到 stdout 或指定文件
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    _s = sys.stdout
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError, OSError):
        pass

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_contract import (  # noqa: E402
    _extract_docx_text,
    _extract_pdf_text,
    _read_input_text,
    extract_date_tokens,
)


def load_file(path: Path) -> str:
    """读取文件内容。

    原先只认 utf-8，`.docx` 却写在用法示例里 —— 传 docx 会把二进制当文本读，
    GBK/UTF-16 的 txt 直接崩。现与审核引擎共用同一套读取器（含 pdf/docx）。
    读取失败改为抛异常：原先这里的 sys.exit(2) 在 MCP 宿主里会直接打死 stdio 服务。
    """
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            content = json.loads(_read_input_text(path))
            return json.dumps(content, ensure_ascii=False, indent=2)
        if suffix == ".docx":
            return _extract_docx_text(path) or ""
        if suffix == ".pdf":
            return _extract_pdf_text(path) or ""
        return _read_input_text(path)
    except Exception as e:
        raise ValueError(f"读取文件失败 {path}：{e}") from e


# 条款标题标记：第X条 / 行首数字编号 / 行首中文编号
_CLAUSE_MARKER_RE = re.compile(
    r'第[一二三四五六七八九十百千\d]+条[ \t]*([^\n]*)'
    r'|(?:^|\n)[ \t]*(\d+)[.、][ \t]*([^\n]*)'
    r'|(?:^|\n)[ \t]*([一二三四五六七八九十]+)[、.][ \t]*([^\n]*)',
)

LONG_TITLE_LIMIT = 50   # 超过此长的"标题"多半是正文行
LONG_TITLE_KEEP = 30    # 超长标题截取前段作为对比键


def extract_clauses(text: str) -> dict[str, str]:
    """从合同文本中提取条款。

    v1.1.5 修复：编号式条款（"1. 标题"/"一、标题"）原把编号组当标题、
    真实标题被吞入正文，导致跨文件对比键全部退化为序号；且三套独立正则串行
    跑会互相覆盖/吞行。现改为标记定位 + 切片：先找全部条款标记（第X条/数字/
    中文编号），相邻标记之间即条款正文，不再依赖易错的嵌套前瞻。
    """
    markers: list[tuple[int, int, str]] = []  # (匹配起点, 标题文本起点, 标题)
    for m in _CLAUSE_MARKER_RE.finditer(text):
        if m.group(1) is not None:
            title, start = m.group(1), m.start(1)
        elif m.group(3) is not None:
            title, start = m.group(3), m.start(3)
        else:
            title, start = m.group(5), m.start(5)
        title = title.strip()
        if not title:
            continue
        # 标题限长：过长的"行"多半是正文里恰好形似编号的句子，不适合直接当对比键。
        # 但它仍然是一个条款边界——原先整条丢弃会让这一段被并进上一条，
        # 两条一起错位，跨文件对比结果整体不可信。超长时截取前段做键。
        if len(title) >= LONG_TITLE_LIMIT:
            title = title[:LONG_TITLE_KEEP].rstrip("，。、；：;, ")
        markers.append((m.start(), start, title))

    clauses: dict[str, str] = {}
    for i, (_, title_start, title) in enumerate(markers):
        # 正文起点：标题行结束位置（本行换行符之后）
        body_start = title_start + len(title)
        nl = text.find("\n", body_start)
        body_start = nl + 1 if nl != -1 else len(text)
        body_end = markers[i + 1][0] if i + 1 < len(markers) else len(text)
        content = text[body_start:body_end].strip()
        # 先到先得：同名条款只保留首次出现，避免互相覆盖。
        if title not in clauses:
            clauses[title] = content

    return clauses


def extract_key_terms(text: str) -> dict[str, Any]:
    """提取合同关键条款信息。"""
    terms = {}

    # 金额
    amounts = re.findall(r'([\d,]+(?:\.\d+)?)\s*元', text)
    if amounts:
        terms["金额"] = amounts

    # 日期
    # 原先只认 `2024年1月15日`，ISO/斜杠写法完全看不见；跨文件对比还会把
    # 同一天的两种写法当成差异。统一到 ISO 字符串后再比，非法日期单独标注。
    dates = []
    for t in extract_date_tokens(text):
        if t.get("date"):
            dates.append(t["date"].isoformat())
        elif t.get("raw"):
            dates.append(f"{t['raw']}（非法日期）")
    if dates:
        terms["日期"] = dates

    # 百分比
    percentages = re.findall(r'(\d+(?:\.\d+)?)\s*%', text)
    if percentages:
        terms["百分比"] = percentages

    # 关键条款关键词
    key_keywords = [
        "违约", "赔偿", "免责", "保密", "知识产权", "争议", "仲裁", "诉讼",
        "解除", "终止", "质保", "验收", "交付", "付款",
    ]
    for keyword in key_keywords:
        if keyword in text:
            terms.setdefault("关键词", []).append(keyword)

    return terms


def _clause_similarity(a: str, b: str) -> float:
    """单条条款正文的相似度（0~1）。相同文本返回 1.0。"""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def compare_contracts(text1: str, text2: str) -> dict:
    """对比两份合同。"""
    # 提取条款
    clauses1 = extract_clauses(text1)
    clauses2 = extract_clauses(text2)

    # 提取关键条款
    terms1 = extract_key_terms(text1)
    terms2 = extract_key_terms(text2)

    # 找出差异
    only_in_1 = {k: v for k, v in clauses1.items() if k not in clauses2}
    only_in_2 = {k: v for k, v in clauses2.items() if k not in clauses1}

    # 找出共同条款但内容不同
    common_different = {}
    for key in clauses1:
        if key in clauses2 and clauses1[key] != clauses2[key]:
            common_different[key] = {
                "file1": clauses1[key][:200] + "..." if len(clauses1[key]) > 200 else clauses1[key],
                "file2": clauses2[key][:200] + "..." if len(clauses2[key]) > 200 else clauses2[key],
                "similarity": round(_clause_similarity(clauses1[key], clauses2[key]) * 100, 1),
            }

    # 比较关键条款
    term_differences = {}
    # set() 的迭代顺序随进程哈希种子变化，报告 diff 每次跑都在抖。
    for term_type in sorted(set(list(terms1.keys()) + list(terms2.keys()))):
        val1 = terms1.get(term_type)
        val2 = terms2.get(term_type)
        if val1 != val2:
            term_differences[term_type] = {
                "file1": val1,
                "file2": val2,
            }

    # 计算相似度
    # 原先只按条款标题集合求交，标题一字不差、正文全被改过的合同会报 100% 相似，
    # 这个分数直接进结论。现改为按标题对齐后逐条比正文（缺失条款计 0）。
    common_keys = [k for k in clauses1 if k in clauses2]
    all_keys = sorted(set(clauses1) | set(clauses2))
    structure_similarity = (len(common_keys) / len(all_keys) * 100) if all_keys else 0.0
    content_total = 0.0
    for key in common_keys:
        content_total += _clause_similarity(clauses1[key], clauses2[key])
    if all_keys:
        similarity = content_total / len(all_keys) * 100
    else:
        similarity = 0.0

    return {
        "comparison_time": datetime.now().isoformat(),
        "summary": {
            "file1_clauses_count": len(clauses1),
            "file2_clauses_count": len(clauses2),
            "common_clauses": len(common_keys),
            "only_in_file1": len(only_in_1),
            "only_in_file2": len(only_in_2),
            "content_differences": len(common_different),
            "similarity_score": round(similarity, 1),
            "structure_similarity": round(structure_similarity, 1),
        },
        "only_in_file1": only_in_1,
        "only_in_file2": only_in_2,
        "content_differences": common_different,
        "term_differences": term_differences,
        "analysis": {
            "missing_in_file2": list(only_in_1.keys()),
            "added_in_file2": list(only_in_2.keys()),
            "modified_clauses": list(common_different.keys()),
        },
    }


def generate_diff_report(report: dict) -> str:
    """生成可读的对比报告。"""
    lines = []
    lines.append("# 合同条款对比报告")
    lines.append(f"\n生成时间：{report['comparison_time']}\n")

    summary = report["summary"]
    lines.append("## 概览\n")
    lines.append(f"- 文件1条款数：{summary['file1_clauses_count']}")
    lines.append(f"- 文件2条款数：{summary['file2_clauses_count']}")
    lines.append(f"- 共同条款数：{summary['common_clauses']}")
    lines.append(f"- 文件1独有条款：{summary['only_in_file1']}")
    lines.append(f"- 文件2独有条款：{summary['only_in_file2']}")
    lines.append(f"- 内容不同条款：{summary['content_differences']}")
    lines.append(f"- 相似度（含正文）：{summary['similarity_score']}%")
    lines.append(f"- 条款结构相似度：{summary['structure_similarity']}%")

    analysis = report["analysis"]

    if analysis["missing_in_file2"]:
        lines.append("\n## 文件2中缺失的条款\n")
        for clause in analysis["missing_in_file2"]:
            lines.append(f"- {clause}")

    if analysis["added_in_file2"]:
        lines.append("\n## 文件2中新增的条款\n")
        for clause in analysis["added_in_file2"]:
            lines.append(f"- {clause}")

    if analysis["modified_clauses"]:
        lines.append("\n## 内容不同的条款\n")
        for clause in analysis["modified_clauses"]:
            lines.append(f"### {clause}\n")
            diff = report["content_differences"][clause]
            lines.append(f"**文件1：**\n{diff['file1']}\n")
            lines.append(f"**文件2：**\n{diff['file2']}\n")

    if report["term_differences"]:
        lines.append("\n## 关键条款差异\n")
        for term_type, diff in report["term_differences"].items():
            lines.append(f"### {term_type}\n")
            lines.append(f"- 文件1：{diff['file1']}")
            lines.append(f"- 文件2：{diff['file2']}")

    return "\n".join(lines)


# ============================================================================
# CLI
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="合同条款对比脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python contract_diff.py --file1 contract1.md --file2 contract2.md
  python contract_diff.py --file1 contract1.docx --file2 contract2.docx --output report.json
        """
    )

    parser.add_argument("--file1", "-f1", required=True, help="第一份合同文件路径")
    parser.add_argument("--file2", "-f2", required=True, help="第二份合同文件路径")
    parser.add_argument("--output", "-o", help="对比报告输出路径")
    parser.add_argument("--format", "-fmt", choices=["json", "markdown"], default="json",
                        help="输出格式（默认json）")

    args = parser.parse_args()

    file1_path = Path(args.file1)
    file2_path = Path(args.file2)

    if not file1_path.exists():
        print(f"错误：文件不存在 {file1_path}", file=sys.stderr)
        sys.exit(2)
    if not file2_path.exists():
        print(f"错误：文件不存在 {file2_path}", file=sys.stderr)
        sys.exit(2)

    # 读取文件
    try:
        text1 = load_file(file1_path)
        text2 = load_file(file2_path)
    except ValueError as e:
        print(f"错误：{e}", file=sys.stderr)
        sys.exit(2)

    # 执行对比
    report = compare_contracts(text1, text2)

    # 输出报告
    if args.format == "markdown":
        output_text = generate_diff_report(report)
    else:
        output_text = json.dumps(report, ensure_ascii=False, indent=2)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output_text, encoding="utf-8")
        print(f"对比报告已保存：{output_path}", file=sys.stderr)
    else:
        print(output_text)

    # 打印摘要
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"合同对比摘要", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)
    print(f"相似度：{report['summary']['similarity_score']}%", file=sys.stderr)
    print(f"文件1独有条款：{report['summary']['only_in_file1']}", file=sys.stderr)
    print(f"文件2独有条款：{report['summary']['only_in_file2']}", file=sys.stderr)
    print(f"内容不同条款：{report['summary']['content_differences']}", file=sys.stderr)


if __name__ == "__main__":
    main()
