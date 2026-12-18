#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对话式公告生成脚本（离线可用，无 LLM 依赖）。

三种使用模式：

1. CLI 交互式：
   python chat_generate.py --template <id>
   逐项询问模板字段，用户自然语言回答，自动提取结构化数据。

2. API 模式（从对话记录提取）：
   python chat_generate.py --conversation <dialog.json> --output <output.md>
   读取对话记录 JSON，提取字段并生成公告 Markdown。

3. 数据直出模式：
   python chat_generate.py --template <id> --data <data.json> --output <output.md>
   直接用已有数据生成公告预览。

字段提取逻辑：
- 日期：YYYY年M月D日 / YYYY-MM-DD / 中文数字日期
- 金额：\\d+万元 / \\d+亿元 / 大写金额
- 证券代码：6位数字
- 百分比：\\d+%
- 公司名：XX股份有限公司 / XX有限公司 / XX集团
- 表格：Markdown 表格格式
- 枚举：匹配模板 options 列表
- 数字：纯数字
- 文本：其他

用法:
  python chat_generate.py --template listed-company-board-resolution
  python chat_generate.py --conversation dialog.json --output announcement.md
  python chat_generate.py --template listed-company-board-resolution --data data.json --output preview.md
  python chat_generate.py --list-templates
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR  # noqa: E402

TEMPLATES_DIR = SKILL_DIR / "templates"
PRESETS_DIR = SKILL_DIR / "presets"

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def find_template(template_id: str) -> dict | None:
    """查找模板（文件名直查 + template_id 字段扫描）。"""
    candidate = TEMPLATES_DIR / f"{template_id}.json"
    if candidate.exists():
        try:
            return json.loads(candidate.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("template_id") == template_id:
                return d
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return None


def list_templates(institution: str | None = None, atype: str | None = None) -> list[dict]:
    """列出所有公告模板（不含 contracts-*.json 合同模板）。"""
    templates = []
    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_") or p.name.startswith("contracts-"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        inst = d.get("institution_type", "")
        ann_type = d.get("announcement_type", "")
        if institution and institution not in inst:
            continue
        if atype and atype not in ann_type:
            continue
        templates.append({
            "template_id": d.get("template_id", p.stem),
            "name_cn": d.get("name_cn", ""),
            "institution_type": inst,
            "announcement_type": ann_type,
            "fields_count": len(d.get("fields", [])),
        })
    return templates


# ---------------------------------------------------------------------------
# 自然语言字段提取
# ---------------------------------------------------------------------------

# 日期
_DATE_CN_RE = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)
_DATE_ISO_RE = re.compile(
    r"(\d{4})-(\d{1,2})-(\d{1,2})"
)
_DATE_CN_NUM_RE = re.compile(
    r"([一二三四五六七八九〇零]{4})\s*年\s*"
    r"([一二三四五六七八九十〇零]{1,3})\s*月\s*"
    r"([一二三四五六七八九十〇零]{1,3})\s*日"
)

# 金额
_AMOUNT_RE = re.compile(
    r"([\d,]+(?:\.\d+)?)\s*(万元|亿元)"
)

# 证券代码
_STOCK_CODE_RE = re.compile(r"\b(\d{6})\b")

# 百分比
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")

# 公司名
# 公司名前缀最少 1 个汉字（让'某某有限公司'等 2 字简称也能命中）；
# 之前要求 2-30 字前缀，会漏掉最短的简称。
_COMPANY_RE = re.compile(
    r"([一-鿿][一-鿿\w（）()]{0,30}?"
    r"(?:股份有限公司|有限责任公司|有限公司|集团有限公司|集团|银行股份有限公司|银行|"
    r"证券股份有限公司|证券|基金管理有限公司|保险股份有限公司|信托有限公司))"
)

# 公司名左侧常见语境词（当事人标签/系动词/介词）。re.search 会从最早的汉字起
# 吞入前导文字（如"甲方是XX有限公司"），提取时须剥离这些高置信度虚词，
# 只保留真正的公司名；不动字号本身（如"华是科技"不会被误伤）。
_COMPANY_LEAD_NOISE = re.compile(
    r"^(?:甲方|乙方|丙方|丁方|双方|各方|一方|供方|需方|买方|卖方"
    r"|委托方|受托方|出借人|借款人|发包人|承包人|出租方|承租方)?"
    r"[：:，,、\s]*(?:是|为|由|即|系|称|乃)?[：:，,、\s]*"
)

# 数字（不用 \b 因为中文字符没有 word boundary）
_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)")

# 中文数字映射
_CN_DIGITS = {
    "〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100}


def _cn_num_to_int(s: str) -> int | None:
    """简单中文数字转整数（支持年份和月日）。

    处理：
    - 单位前：当前位 × 单位权（如 '二十' = 2 × 10 = 20）
    - 连续数字：按十进制累加（如 '二〇二六' = 2026）
    - 单位后遇新数字：先结算旧位，再开始新位（'二十三' = 2×10+3 = 23）

    实现：
    1. 先把字符串切成两段：单位前段（如'二'）和单位后段；
    2. 单位前段是纯数字，按十进制连接为整数；
    3. 单位后段重复相同逻辑再相加。
    """
    if not s:
        return None

    def parse_digits(digit_str):
        """纯数字字符串 -> 整数。空返回 0。"""
        n = 0
        for ch in digit_str:
            if ch not in _CN_DIGITS:
                return None
            n = n * 10 + _CN_DIGITS[ch]
        return n

    def _parse(sub):
        """递归解析含十/百单位的字符串。"""
        if not sub:
            return 0
        # 在第一个单位前切分（单位前是纯数字，单位后继续递归）
        for i, ch in enumerate(sub):
            if ch in _CN_UNITS:
                prefix = sub[:i]              # 单位前的数字
                rest = sub[i + 1:]            # 单位后剩余
                if prefix == "":
                    base = 1                  # '十' / '百' 隐含 1
                else:
                    base = parse_digits(prefix)
                    if base is None:
                        return None
                value = base * _CN_UNITS[ch] + _parse(rest)
                return value
        # 没有单位：纯数字
        return parse_digits(sub)

    result = _parse(s)
    return result if result is not None else None


def extract_date(text: str) -> str | None:
    """从文本中提取日期，返回 YYYY-MM-DD 格式。"""
    # 标准中文日期
    m = _DATE_CN_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            pass
    # ISO 日期
    m = _DATE_ISO_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            pass
    # 中文数字日期
    m = _DATE_CN_NUM_RE.search(text)
    if m:
        y = _cn_num_to_int(m.group(1))
        mo = _cn_num_to_int(m.group(2))
        d = _cn_num_to_int(m.group(3))
        if y and mo and d:
            try:
                return date(y, mo, d).isoformat()
            except ValueError:
                pass
    return None


def extract_amount(text: str) -> tuple[float | None, str | None]:
    """从文本中提取金额，返回 (数值, 单位)。"""
    m = _AMOUNT_RE.search(text)
    if m:
        val = float(m.group(1).replace(",", ""))
        unit = m.group(2)
        return val, unit
    return None, None


def extract_stock_code(text: str) -> str | None:
    m = _STOCK_CODE_RE.search(text)
    return m.group(1) if m else None


def extract_percent(text: str) -> float | None:
    m = _PERCENT_RE.search(text)
    return float(m.group(1)) if m else None


def extract_company_name(text: str) -> str | None:
    m = _COMPANY_RE.search(text)
    if not m:
        return None
    # 剥离左侧语境词（甲方/乙方/是/为/由…），避免把整串当作公司名
    name = _COMPANY_LEAD_NOISE.sub("", m.group(1))
    return name or None


def extract_number(text: str) -> float | None:
    m = _NUMBER_RE.search(text)
    return float(m.group(1)) if m else None


def extract_table(text: str) -> str | None:
    """检测 Markdown 表格格式。"""
    lines = text.strip().splitlines()
    table_lines = [l for l in lines if l.strip().startswith("|")]
    if len(table_lines) >= 2:
        return "\n".join(table_lines)
    return None


def extract_enum(text: str, options: list[str]) -> str | None:
    """从文本中匹配枚举选项。

    仅做正向匹配（选项是用户输入的子串），不做反向匹配（用户输入是选项的子串），
    避免"甲"误匹配"甲方"、"不"误匹配"不同意"等误判。
    """
    text_lower = text.lower().strip()
    for opt in options:
        if opt.lower() in text_lower:
            return opt
    return None


def extract_field_value(text: str, field: dict) -> Any:
    """根据字段类型从文本中提取值。"""
    ftype = field.get("type", "string")
    key = field.get("key", "")

    if ftype == "date":
        return extract_date(text)
    elif ftype == "currency":
        val, unit = extract_amount(text)
        if val is not None:
            return f"{val}{unit}" if unit else str(val)
        return None
    elif ftype == "percentage":
        pct = extract_percent(text)
        return pct if pct is not None else None
    elif ftype == "number":
        num = extract_number(text)
        return num if num is not None else None
    elif ftype == "enum":
        options = field.get("options", [])
        return extract_enum(text, options)
    elif ftype == "table":
        return extract_table(text)
    elif ftype == "boolean":
        text_lower = text.lower().strip()
        # 先检查否定词（多字符优先，避免"不同意"被"同意"误判为 True）
        # "不"太宽泛（"不错"也会误判），改为更精确的否定词组
        no_words = ("不同意", "反对", "否", "没有", "不对", "false", "no")
        if any(w in text_lower for w in no_words):
            return False
        yes_words = ("是", "有", "对", "true", "yes", "同意")
        if any(w in text_lower for w in yes_words):
            return True
        return None
    else:
        # string / text：证券代码和公司名优先提取
        if "stock_code" in key or "证券代码" in key:
            code = extract_stock_code(text)
            if code:
                return code
        if "company_name" in key or "公司名称" in key:
            name = extract_company_name(text)
            if name:
                return name
        # 日期字段 key 包含 date
        if "date" in key.lower():
            d = extract_date(text)
            if d:
                return d
        # 默认返回原文（去掉首尾空白）
        stripped = text.strip()
        return stripped if stripped else None


# ---------------------------------------------------------------------------
# 对话记录解析（API 模式）
# ---------------------------------------------------------------------------


def parse_conversation(dialog: list[dict]) -> dict:
    """从对话记录中提取字段值。

    dialog 格式: [{"role": "user"|"assistant", "content": "..."}, ...]

    提取策略：
    1. assistant 问了什么问题 → 推断期望的字段类型
    2. user 回答了什么 → 提取对应字段值
    3. 如果对话中有明确的 key=value 格式，直接解析
    """
    data: dict[str, Any] = {}

    # 先扫描明确的 key=value 格式
    for msg in dialog:
        content = msg.get("content", "")
        # key=value 或 key：value
        for m in re.finditer(r"(\w+)[=:：]\s*(.+?)(?:\n|$)", content):
            key, val = m.group(1).strip(), m.group(2).strip()
            if val:
                data[key] = val

    # 逐轮提取
    for i, msg in enumerate(dialog):
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")

        # 日期
        d = extract_date(content)
        if d:
            # 根据上下文判断是哪个日期字段
            context = ""
            if i > 0:
                context = dialog[i - 1].get("content", "")
            if "召开" in context or "会议" in context:
                data.setdefault("meeting_date", d)
            elif "披露" in context or "公告" in context or "发布" in context:
                data.setdefault("publish_date", d)
            elif "通知" in context:
                data.setdefault("notice_date", d)
            else:
                # 通用日期字段
                date_keys = [k for k in data if "date" in k.lower() or "日期" in k]
                if not date_keys:
                    data.setdefault("publish_date", d)

        # 证券代码
        code = extract_stock_code(content)
        if code:
            data.setdefault("stock_code", code)

        # 公司名
        name = extract_company_name(content)
        if name:
            data.setdefault("company_name", name)

        # 金额
        val, unit = extract_amount(content)
        if val is not None:
            key = f"amount_{unit}" if unit else "amount"
            data.setdefault(key, val)

        # 百分比
        pct = extract_percent(content)
        if pct is not None:
            data.setdefault("percentage", pct)

    return data


# ---------------------------------------------------------------------------
# Markdown 公告生成
# ---------------------------------------------------------------------------


def _heading_prefix(level: str, default: int = 2) -> str:
    """把模板里的 H1/H2/H3 或整数层级换成 Markdown 前缀。"""
    if isinstance(level, int):
        return "#" * level
    return "#" * {"H1": 1, "H2": 2, "H3": 3, "H4": 4}.get(str(level), default)


def _render_section_lines(section: dict, data: dict, fields: dict, depth: int = 2) -> list[str]:
    """递归渲染单个章节及其 subsections。

    与 render_markdown_preview.render_section / render_html_preview 保持一致：
    模板结构支持 subsections 无限嵌套，此前只渲染顶层 sections 会静默丢掉子章节。
    """
    lines: list[str] = []

    heading = section.get("heading", "")
    if heading:
        # 标题本身也可能是变量（如政府文件 `${document_type}标题`），
        # 不渲染会把占位符原样留在成品标题里。
        heading = _render_template(heading, data, fields)
        numbering = section.get("numbering")
        if numbering and heading:
            heading = f"{numbering} {heading}".strip()
        if heading:
            level = section.get("level") or f"H{min(depth, 4)}"
            lines.append(f"{_heading_prefix(level, depth)} {heading}")
            lines.append("")

    body = section.get("body", "")
    if body:
        rendered = _render_template(body, data, fields)
        if rendered:
            lines.append(rendered)
            lines.append("")

    # 表格
    table = section.get("table")
    if table:
        columns = table.get("columns", [])
        caption = table.get("caption")
        if caption:
            cap = _render_template(caption, data, fields)
            if cap:
                lines.append(f"*{cap}*")
                lines.append("")

        rows: list[list[str]] = []
        for row in table.get("rows", []):
            rows.append([_render_template(str(c), data, fields) for c in row])

        rows_tpl = table.get("rows_template", "")
        if rows_tpl:
            vm = re.search(r"\$\{(\w+)\}", rows_tpl)
            rows_data = data.get(vm.group(1)) if vm else None
            if isinstance(rows_data, list):
                # 与 render_markdown_preview.render_table 一致：${key} 指向 list[list] 或 list[dict]
                for item in rows_data:
                    if isinstance(item, dict):
                        rows.append([
                            _render_template(str(item.get(col, "")), data, fields)
                            for col in columns
                        ])
                    elif isinstance(item, (list, tuple)):
                        rows.append([_render_template(str(c), data, fields) for c in item])
                    else:
                        rows.append([_render_template(str(item), data, fields)])
            else:
                rendered = _render_template(rows_tpl, data, fields)
                for row_line in (rendered or "").splitlines():
                    row_line = row_line.strip().strip("|")
                    if row_line:
                        rows.append([c.strip() for c in row_line.split("|")])

        if not columns and rows:
            columns = [f"列{i + 1}" for i in range(len(rows[0]))]
        if columns:
            lines.append("| " + " | ".join(columns) + " |")
            lines.append("| " + " | ".join(["---"] * len(columns)) + " |")
            for row in rows:
                row = list(row[: len(columns)])
                row += [""] * (len(columns) - len(row))
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")

    # 图表占位（与预览渲染器对齐，否则 Word/Markdown 成品缺图表段）
    chart = section.get("chart")
    if chart:
        title = _render_template(chart.get("title", "图表"), data, fields)
        lines.append(f"*【图表：{title} ({chart.get('type', 'bar')})】*")
        lines.append("")

    for sub in section.get("subsections") or []:
        lines.extend(_render_section_lines(sub, data, fields, depth + 1))

    return lines


def generate_markdown(template: dict, data: dict) -> str:
    """根据模板和数据生成公告 Markdown。"""
    structure = template.get("structure", {})
    fields = {f["key"]: f for f in template.get("fields", [])}

    lines: list[str] = []

    # 标题
    title_tpl = structure.get("title", {}).get("text", "")
    title = _render_template(title_tpl, data, fields)
    if title:
        level = structure.get("title", {}).get("level", "H1")
        prefix = "#" * {"H1": 1, "H2": 2, "H3": 3}.get(level, 1)
        lines.append(f"{prefix} {title}")
        lines.append("")

    # 副标题
    subtitle = structure.get("subtitle", {})
    if subtitle:
        sub_text = _render_template(subtitle.get("text", ""), data, fields)
        if sub_text:
            level = subtitle.get("level", "H2")
            prefix = "#" * {"H1": 1, "H2": 2, "H3": 3}.get(level, 2)
            lines.append(f"{prefix} {sub_text}")
            lines.append("")

    # 披露头
    disclosure = structure.get("disclosure_header", {})
    if disclosure.get("enabled"):
        header_text = _render_template(disclosure.get("text_template", ""), data, fields)
        if header_text:
            lines.append(f"> {header_text}")
            lines.append("")

    # 章节
    for section in structure.get("sections", []):
        lines.extend(_render_section_lines(section, data, fields))

    # 落款
    signature = structure.get("signature", {})
    if signature:
        sig_text = _render_template(signature.get("text_template", ""), data, fields)
        if sig_text:
            align = signature.get("align", "right")
            if align == "right":
                for sig_line in sig_text.splitlines():
                    lines.append(f"<div align='right'>{sig_line}</div>")
            elif align == "center":
                for sig_line in sig_text.splitlines():
                    lines.append(f"<div align='center'>{sig_line}</div>")
            else:
                lines.append(sig_text)
            lines.append("")

    return "\n".join(lines)


def _render_template(tpl: str, data: dict, fields: dict) -> str:
    """渲染模板字符串：${key} 变量、${key:+content} 条件块、${key:-默认内容}。"""
    if not tpl:
        return ""

    result = tpl

    # 条件块: ${key:+content} — key 有值且非空时展开 content，否则移除整段
    def _replace_cond(m):
        key = m.group(1)
        content = m.group(2)
        val = data.get(key)
        if val is not None and val != "" and val != []:
            # 条件内容中也支持嵌套变量
            return _render_template(content, data, fields)
        return ""

    # 允许条件块内容包含一层 ${...}（与 render_markdown_preview.COND_VAR_RE 对齐），
    # 旧式 [^}]* 会在内层 } 处提前截断，导致 ${company:+${company}（盖章）} 输出残缺
    result = re.sub(r"\$\{(\w+):+\+((?:[^{}]|\$\{[^{}]*\})*)\}", _replace_cond, result)

    # 默认值块: ${key:-默认内容} — key 为空时回退到默认内容
    def _replace_default(m):
        key = m.group(1)
        content = m.group(2)
        val = data.get(key)
        if val is not None and val != "" and val != []:
            if isinstance(val, bool):
                return "是" if val else "否"
            return str(val)
        return _render_template(content, data, fields)

    result = re.sub(r"\$\{(\w+):-((?:[^{}]|\$\{[^{}]*\})*)\}", _replace_default, result)

    # 简单变量: ${key}
    def _replace_var(m):
        key = m.group(1)
        val = data.get(key)
        if val is None:
            return m.group(0)  # 保留占位符
        if isinstance(val, bool):
            return "是" if val else "否"
        if isinstance(val, (int, float)):
            return str(val)
        return str(val)

    result = re.sub(r"\$\{(\w+)\}", _replace_var, result)

    return result


def validate_data(template: dict, data: dict) -> list[str]:
    """返回缺失的必填字段标签列表。"""
    missing: list[str] = []
    for field in template.get("fields", []):
        if not field.get("required", False):
            continue
        key = field.get("key", "")
        val = data.get(key)
        if val is None or val == "" or val == []:
            missing.append(field.get("label", key))
    return missing


PLACEHOLDER_RE = re.compile(r"\$\{(\w+)[^}]*\}")


def find_unfilled_placeholders(markdown: str) -> list[str]:
    """列出成品里仍残留的 ${key...} 占位符（模板变量未被数据填充）。"""
    return sorted(set(PLACEHOLDER_RE.findall(markdown)))


# ---------------------------------------------------------------------------
# CLI 交互式模式
# ---------------------------------------------------------------------------


def interactive_generate(template_id: str, output_path: str | None = None) -> tuple[str, dict]:
    """CLI 交互式公告生成。返回 (markdown, data)。"""
    tpl = find_template(template_id)
    if tpl is None:
        print(f"✗ 模板未找到: {template_id}", file=sys.stderr)
        sys.exit(1)

    print(f"公告模板: {tpl.get('name_cn', template_id)}")
    print(f"机构类型: {tpl.get('institution_type', '?')}")
    print(f"公告类型: {tpl.get('announcement_type', '?')}")
    if tpl.get("description"):
        print(f"说明: {tpl['description']}")
    print()
    print("请按提示输入信息（直接回车跳过可选字段，输入 q 退出）：")
    print("=" * 60)

    data: dict[str, Any] = {}
    fields = tpl.get("fields", [])

    for field in fields:
        key = field.get("key", "")
        label = field.get("label", key)
        ftype = field.get("type", "string")
        required = field.get("required", False)
        default = field.get("default")
        placeholder = field.get("placeholder", "")
        options = field.get("options", [])
        unit = field.get("unit", "")
        help_text = field.get("help", "")

        # 构造提示
        prompt_parts = [f"[{label}]"]
        if ftype == "enum" and options:
            prompt_parts.append(f"({'/'.join(options)})")
        if unit:
            prompt_parts.append(f"（{unit}）")
        if required:
            prompt_parts.append("*")
        if default is not None:
            prompt_parts.append(f"[默认: {default}]")
        if placeholder:
            prompt_parts.append(f"（{placeholder}）")
        prompt_str = " ".join(prompt_parts)

        if help_text:
            print(f"  💡 {help_text}")

        # 读取输入
        try:
            user_input = input(f"{prompt_str}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消。")
            sys.exit(0)

        if user_input.lower() == "q":
            print("已取消。")
            sys.exit(0)

        # 处理输入
        if not user_input:
            if default is not None:
                data[key] = default
            elif required:
                print(f"  ⚠ 必填字段 {label} 不能为空，请重新输入")
                # 重新读取
                try:
                    user_input = input(f"{prompt_str}: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\n已取消。")
                    sys.exit(0)
                if user_input:
                    val = extract_field_value(user_input, field)
                    if val is not None:
                        data[key] = val
                    else:
                        data[key] = user_input
            continue

        # 提取字段值
        val = extract_field_value(user_input, field)
        if val is not None:
            data[key] = val
            if ftype == "date":
                print(f"  → 解析为日期: {val}")
            elif ftype == "currency":
                print(f"  → 解析为金额: {val}")
            elif ftype == "number":
                print(f"  → 解析为数字: {val}")
        else:
            # 无法提取，使用原文
            data[key] = user_input
            if required and ftype in ("date", "number", "currency", "percentage"):
                print(f"  ⚠ 无法从 \"{user_input}\" 中解析{label}，将使用原文")

    print()
    print("=" * 60)
    print("信息收集完成，正在生成公告...")

    md = generate_markdown(tpl, data)

    # 输出
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"✓ 公告已生成: {out}")

        # 同时保存 data.json
        data_path = out.with_suffix(".data.json")
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✓ 字段数据已保存: {data_path}")
    else:
        print()
        print(md)

    return md, data


# ---------------------------------------------------------------------------
# API 模式
# ---------------------------------------------------------------------------


def conversation_generate(
    conversation_path: str,
    template_id: str | None = None,
    output_path: str | None = None,
) -> tuple[str, dict]:
    """从对话记录生成公告。返回 (markdown, data)。"""
    conv_path = Path(conversation_path)
    if not conv_path.exists():
        print(f"✗ 对话记录文件不存在: {conversation_path}", file=sys.stderr)
        sys.exit(1)

    try:
        dialog = json.loads(conv_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"✗ 对话记录解析失败: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(dialog, list):
        print("✗ 对话记录格式错误：顶层应为数组", file=sys.stderr)
        sys.exit(1)

    # 从对话中提取字段
    data = parse_conversation(dialog)

    # 确定模板
    tpl = None
    if template_id:
        tpl = find_template(template_id)
        if tpl is None:
            print(f"✗ 模板未找到: {template_id}", file=sys.stderr)
            sys.exit(1)
    else:
        # 尝试从对话内容推断模板
        full_text = " ".join(msg.get("content", "") for msg in dialog)
        tpl = _infer_template(full_text)

    if tpl is None:
        print("✗ 无法确定模板，请用 --template 指定", file=sys.stderr)
        sys.exit(1)

    print(f"使用模板: {tpl.get('name_cn', tpl.get('template_id', '?'))}")

    # 对话中提取的字段可能不全，对缺失的必填字段给出提示
    missing_required = []
    for field in tpl.get("fields", []):
        if field.get("required") and field.get("key") not in data:
            missing_required.append(field.get("label", field.get("key", "")))

    if missing_required:
        print(f"⚠ 对话中未提取到以下必填字段: {', '.join(missing_required)}")
        print("  生成的公告中这些字段将保留为占位符。")

    md = generate_markdown(tpl, data)

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"✓ 公告已生成: {out}")

        data_path = out.with_suffix(".data.json")
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✓ 字段数据已保存: {data_path}")
    else:
        print()
        print(md)

    return md, data


def _infer_template(text: str) -> dict | None:
    """从文本内容推断最可能的模板。"""
    text_lower = text.lower()

    # 关键词 → 模板类型映射
    keyword_map = {
        "董事会决议": "listed-company-board-resolution",
        "股东大会": "listed-company-shareholders-meeting-resolution",
        "年度报告": "listed-company-annual-report",
        "年报": "listed-company-annual-report",
        "半年报": "listed-company-interim-report",
        "季度报告": "listed-company-quarterly-report",
        "分红": "listed-company-dividend",
        "高管变动": "listed-company-executive-change",
        "人事任免": "government-personnel-appointment",
        "招标": "bidding-tender-notice",
        "中标": "bidding-result",
        "采购": "institution-procurement",
    }

    for keyword, template_id in keyword_map.items():
        if keyword in text:
            tpl = find_template(template_id)
            if tpl:
                return tpl

    return None


# ---------------------------------------------------------------------------
# 数据直出模式
# ---------------------------------------------------------------------------


def data_generate(
    template_id: str,
    data_path: str,
    output_path: str | None = None,
) -> str:
    """用已有数据生成公告预览。"""
    tpl = find_template(template_id)
    if tpl is None:
        print(f"✗ 模板未找到: {template_id}", file=sys.stderr)
        sys.exit(1)

    dp = Path(data_path)
    if not dp.exists():
        print(f"✗ 数据文件不存在: {data_path}", file=sys.stderr)
        sys.exit(1)

    try:
        data = json.loads(dp.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"✗ 数据文件解析失败: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(data, dict):
        print("✗ 数据文件顶层必须是 object", file=sys.stderr)
        sys.exit(1)

    md = generate_markdown(tpl, data)

    missing = validate_data(tpl, data)
    if missing:
        print(f"⚠ 缺少必填字段: {', '.join(missing)}", file=sys.stderr)
    unfilled = find_unfilled_placeholders(md)
    if unfilled:
        print(f"⚠ 成品仍残留占位符: {', '.join(unfilled)}", file=sys.stderr)

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"✓ 公告已生成: {out}")
    else:
        print(md)

    return md


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="对话式公告生成（离线可用，无 LLM 依赖）")
    parser.add_argument("--template", help="模板 id")
    parser.add_argument("--conversation", help="对话记录 JSON 文件路径")
    parser.add_argument("--data", help="字段数据 JSON 文件路径")
    parser.add_argument("--output", help="输出公告文件路径（.md）")
    parser.add_argument("--list-templates", action="store_true",
                        help="列出所有可用模板")
    parser.add_argument("--institution", help="按机构类型筛选模板")
    return parser


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_templates:
        templates = list_templates(args.institution)
        print(f"可用模板（共 {len(templates)} 个）")
        print("-" * 60)
        for t in templates:
            print(f"[{t['template_id']}] {t['name_cn']}")
            print(f"    机构: {t['institution_type']}  类型: {t['announcement_type']}  "
                  f"字段: {t['fields_count']}")
        return 0

    if args.conversation:
        conversation_generate(args.conversation, args.template, args.output)
        return 0

    if args.template:
        if args.data:
            data_generate(args.template, args.data, args.output)
        else:
            interactive_generate(args.template, args.output)
        return 0

    # 无参数：显示帮助
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
