#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Markdown 结构预览生成：根据模板 JSON + 用户数据，渲染公告骨架 Markdown。

使用默认 python 运行：
  python scripts/render_markdown_preview.py \\
      --template <template_id> --data <data.json> --output <preview.md>

模板查找：扫描 templates/ 下所有 *.json（跳过 _ 前缀），匹配 template_id 字段。
变量替换：支持 ${field_key} 与 {field_key} 两种占位符。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR
TEMPLATES_DIR = SKILL_DIR / "templates"

# 变量占位符正则：${key} 与 {key}
DOLLAR_VAR_RE = re.compile(r"\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
BRACE_VAR_RE = re.compile(r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!\})")
# 条件块 ${var:+content}：var 有值且非空时保留 content（内层 ${var} 由普通替换处理），否则整段移除
COND_VAR_RE = re.compile(r"\$\{(\w+):\+((?:[^{}]|\$\{\w+\})*)\}")
# 默认值块 ${var:-content}：var 为空时回退 content
DEFAULT_VAR_RE = re.compile(r"\$\{(\w+):-((?:[^{}]|\$\{\w+\})*)\}")


# --------------------------------------------------------------------------- #
# 模板加载
# --------------------------------------------------------------------------- #
def load_template(template_id: str) -> dict:
    """扫描 templates/ 下所有 JSON，匹配 template_id。"""
    if not TEMPLATES_DIR.exists():
        raise FileNotFoundError(f"模板目录不存在: {TEMPLATES_DIR}")
    candidates = []
    for json_path in TEMPLATES_DIR.rglob("*.json"):
        if json_path.name.startswith("_"):
            continue
        candidates.append(json_path)
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                tpl = json.load(f)
            if isinstance(tpl, dict) and tpl.get("template_id") == template_id:
                return tpl
        except (json.JSONDecodeError, OSError) as exc:
            print(f"[WARN] 跳过无法解析的模板文件 {json_path}: {exc}", file=sys.stderr)
            continue
    raise FileNotFoundError(
        f"未找到 template_id={template_id!r} 的模板（扫描了 {len(candidates)} 个文件）"
    )


def load_data(data_path: str) -> dict:
    """加载用户数据 JSON。"""
    p = Path(data_path)
    if not p.exists():
        raise FileNotFoundError(f"数据文件不存在: {p}")
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"数据文件必须是 JSON 对象，得到 {type(data).__name__}")
    return data


# --------------------------------------------------------------------------- #
# 变量替换
# --------------------------------------------------------------------------- #
def _format_value(val, data) -> str:
    """把字段值格式化为字符串。"""
    if val is None:
        return ""
    if isinstance(val, (list, dict)):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def substitute(text: str, data: dict) -> str:
    """替换 ${key} 与 {key} 占位符。未提供的数据保留原占位符。"""
    if not text:
        return text

    def repl_dollar(m):
        key = m.group(1)
        if key in data:
            return _format_value(data.get(key), data)
        return m.group(0)

    def repl_brace(m):
        key = m.group(1)
        if key in data:
            return _format_value(data.get(key), data)
        return m.group(0)

    def repl_cond(m):
        var, content = m.group(1), m.group(2)
        val = data.get(var)
        if val is None or val == "":
            return ""
        return content  # 内层 ${var} 由下方普通替换处理

    text = COND_VAR_RE.sub(repl_cond, text)

    def repl_default(m):
        var, content = m.group(1), m.group(2)
        val = data.get(var)
        if val is None or val == "":
            return content  # 内层 ${var} 由下方普通替换处理
        return _format_value(val, data)

    text = DEFAULT_VAR_RE.sub(repl_default, text)
    text = DOLLAR_VAR_RE.sub(repl_dollar, text)
    text = BRACE_VAR_RE.sub(repl_brace, text)
    return text


# --------------------------------------------------------------------------- #
# Markdown 渲染
# --------------------------------------------------------------------------- #
HEADING_PREFIX = {"H1": "#", "H2": "##", "H3": "###", "H4": "####"}


def _heading_line(text: str, level: str) -> str:
    prefix = HEADING_PREFIX.get(level, "##")
    return f"{prefix} {text}".rstrip()


def render_table(table: dict, data: dict) -> list:
    """渲染 markdown 表格，返回行列表。"""
    lines = []
    cols = table.get("columns", []) or []
    caption = table.get("caption")
    if caption:
        lines.append(f"*{substitute(caption, data)}*")
        lines.append("")
    rows_static = table.get("rows", []) or []
    rows_template = table.get("rows_template")

    # 收集所有行
    rendered_rows = []
    for row in rows_static:
        rendered_rows.append([substitute(str(c), data) for c in row])
    if rows_template:
        # rows_template 引用 ${field_key}，期望该字段是 list[list] 或 list[dict]
        field_key = rows_template
        # 提取模板里引用的 key
        m = DOLLAR_VAR_RE.search(rows_template)
        if m:
            field_key = m.group(1)
        val = data.get(field_key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, list):
                    rendered_rows.append([substitute(str(c), data) for c in item])
                elif isinstance(item, dict):
                    # 按 cols 顺序取值
                    rendered_rows.append([
                        substitute(str(item.get(_col_key(c, cols), "")), data)
                        for c in cols
                    ])

    if not cols and rendered_rows:
        # 无列头但有数据 -> 用第一行作列头
        cols = [f"列{i+1}" for i in range(len(rendered_rows[0]))]

    if cols:
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join(["---"] * len(cols)) + " |")
        for row in rendered_rows:
            # 补齐列数
            while len(row) < len(cols):
                row.append("")
            row = row[: len(cols)]
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")
    return lines


def _col_key(col_label: str, cols) -> str:
    """从列标题反推字段 key（简单启发：中文标签找不到时回退）。"""
    return col_label


def render_section(section: dict, data: dict, depth: int = 2) -> list:
    """递归渲染章节，返回行列表。"""
    lines = []
    heading = section.get("heading", "")
    if heading:
        # 编号：仅当模板显式提供 numbering 时才加前缀
        numbering = section.get("numbering")
        if numbering:
            heading = f"{numbering} {heading}".strip()
        # 层级：以模板 section.level 为准，缺省按递归深度兜底（depth 2 -> H2）
        level = section.get("level")
        if isinstance(level, int):
            level = f"H{level}"
        if not level:
            level = f"H{min(depth, 4)}"
        lines.append(_heading_line(substitute(heading, data), level))
        lines.append("")

    body = section.get("body")
    if body:
        lines.append(substitute(body, data))
        lines.append("")

    table = section.get("table")
    if table:
        lines.extend(render_table(table, data))

    chart = section.get("chart")
    if chart:
        title = chart.get("title", "图表")
        lines.append(f"*【图表：{substitute(title, data)} ({chart.get('type', 'bar')})】*")
        lines.append("")

    subsections = section.get("subsections") or []
    for sub in subsections:
        lines.extend(render_section(sub, data, depth + 1))

    return lines


def render_markdown(template: dict, data: dict) -> str:
    """根据模板与数据生成完整 Markdown。"""
    lines = []
    structure = template.get("structure", {}) or {}

    # 披露头
    disclosure = structure.get("disclosure_header") or {}
    if disclosure.get("enabled"):
        text_tpl = disclosure.get("text_template", "")
        if text_tpl:
            lines.append(substitute(text_tpl, data))
            lines.append("")
            lines.append("---")
            lines.append("")

    # 标题
    title_obj = structure.get("title") or {}
    if title_obj.get("text"):
        lines.append(_heading_line(
            substitute(title_obj["text"], data),
            title_obj.get("level", "H1"),
        ))
        lines.append("")

    # 副标题
    subtitle_obj = structure.get("subtitle") or {}
    if subtitle_obj.get("text"):
        lines.append(_heading_line(
            substitute(subtitle_obj["text"], data),
            subtitle_obj.get("level", "H2"),
        ))
        lines.append("")

    # 章节（编号前缀在 render_section 内统一处理）
    sections = structure.get("sections") or []
    for section in sections:
        lines.extend(render_section(section, data, depth=2))

    # 落款
    signature = structure.get("signature") or {}
    if signature.get("text_template"):
        lines.append("")
        sig_text = substitute(signature["text_template"], data)
        align = signature.get("align", "right")
        if align == "center":
            lines.append(f"<div align=\"center\">")
            lines.append(sig_text.replace("\n", "  \n"))
            lines.append("</div>")
        elif align == "left":
            lines.append(sig_text)
        else:
            # right 对齐用 HTML
            lines.append(f"<div align=\"right\">")
            lines.append(sig_text.replace("\n", "  \n"))
            lines.append("</div>")

    # 清理多余空行
    md = "\n".join(lines)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="根据模板 + 数据生成公告 Markdown 结构预览",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--template", default="",
                        help="模板 ID（template_id），如 listed-company-annual-report")
    parser.add_argument("--data", default="", help="用户数据 JSON 文件路径")
    parser.add_argument("--output", default="",
                        help="输出 Markdown 文件路径；不传则仅 print 到 stdout")
    return parser


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.template:
        parser.error("缺少 --template 参数")
    if not args.data:
        parser.error("缺少 --data 参数")

    try:
        template = load_template(args.template)
        data = load_data(args.data)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    try:
        markdown = render_markdown(template, data)
    except Exception as exc:
        print(f"[ERROR] 渲染失败: {exc}", file=sys.stderr)
        return 1

    # 同时 print 到 stdout
    print(markdown)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(markdown)
        print(f"\n[OK] 已写入: {output_path}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
