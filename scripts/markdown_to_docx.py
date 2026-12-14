#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill Markdown -> Word 转换脚本。

把用户编辑后的 Markdown 转成格式化的 .docx，保留标题/段落/表格/列表/加粗/斜体。
支持应用风格预设的字体字号配置。

用法:
  python markdown_to_docx.py --input <preview.md> --output <output.docx> [--preset listed-disclosure]
  python markdown_to_docx.py --input <preview.md> --output <output.docx> --preset government-redhead

用于分支 A 的"预览修改后导出"流程：
  1. render_markdown_preview.py 生成预览 Markdown
  2. 用户编辑修改 Markdown
  3. 本脚本把修改后的 Markdown 转成 Word
  4. convert_pdf.py 转 PDF
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

try:
    from docx import Document
    from docx.shared import Pt, Twips, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
except ImportError:
    print("[md2docx] ✗ python-docx 未安装，请运行: pip install python-docx", file=sys.stderr)
    sys.exit(1)

from _paths import SKILL_DIR
PRESETS_DIR = SKILL_DIR / "presets"
FONT_REGISTRY_PATH = SKILL_DIR / "fonts" / "font-registry.json"


# ============================================================================
# 字体与预设加载
# ============================================================================

def load_preset(preset_id: str) -> dict:
    p = PRESETS_DIR / f"{preset_id}.json"
    if not p.exists():
        print(f"[md2docx] 预设 {preset_id} 不存在，用 listed-disclosure", file=sys.stderr)
        p = PRESETS_DIR / "listed-disclosure.json"
    return json.loads(p.read_text(encoding="utf-8"))


def load_font_registry() -> dict | None:
    if FONT_REGISTRY_PATH.exists():
        return json.loads(FONT_REGISTRY_PATH.read_text(encoding="utf-8"))
    return None


def resolve_font(requested: str, registry: dict | None) -> str:
    if not registry:
        return requested
    info = registry.get("fonts", {}).get(requested)
    return info["actual"] if info else requested


# ============================================================================
# Markdown 解析器
# ============================================================================

class MarkdownParser:
    """解析 Markdown 文本为结构化元素列表。"""

    def __init__(self, text: str):
        self.lines = text.split("\n")
        self.pos = 0
        self.elements: list[dict] = []

    def parse(self) -> list[dict]:
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.strip():
                self.pos += 1
                continue
            # 标题
            m = re.match(r'^(#{1,6})\s+(.+)$', line)
            if m:
                level = len(m.group(1))
                text = m.group(2).strip()
                self.elements.append({"type": "heading", "level": level, "text": text})
                self.pos += 1
                continue
            # 分隔线
            if re.match(r'^-{3,}\s*$', line) or re.match(r'^\*{3,}\s*$', line):
                self.elements.append({"type": "hr"})
                self.pos += 1
                continue
            # 表格（| 开头）
            if line.strip().startswith("|"):
                table = self._parse_table()
                if table:
                    self.elements.append(table)
                    continue
            # HTML div（对齐落款等）
            if line.strip().startswith("<div"):
                html_block = self._parse_html_block()
                if html_block:
                    self.elements.append(html_block)
                    continue
            # 无序列表
            if re.match(r'^[\-\*]\s+', line):
                items = self._parse_list(ordered=False)
                self.elements.append({"type": "list", "ordered": False, "items": items})
                continue
            # 有序列表
            if re.match(r'^\d+\.\s+', line):
                items = self._parse_list(ordered=True)
                self.elements.append({"type": "list", "ordered": True, "items": items})
                continue
            # 普通段落（连续非空行）
            para_lines = [line]
            self.pos += 1
            while self.pos < len(self.lines):
                next_line = self.lines[self.pos]
                if (not next_line.strip() or
                    re.match(r'^#{1,6}\s+', next_line) or
                    next_line.strip().startswith("|") or
                    re.match(r'^[\-\*]\s+', next_line) or
                    re.match(r'^\d+\.\s+', next_line) or
                    re.match(r'^-{3,}\s*$', next_line) or
                    next_line.strip().startswith("<div")):
                    break
                para_lines.append(next_line)
                self.pos += 1
            self.elements.append({"type": "paragraph", "text": "\n".join(para_lines)})
        return self.elements

    def _parse_table(self) -> dict | None:
        rows = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos].strip()
            if not line.startswith("|"):
                break
            # 解析行：| col1 | col2 | -> [col1, col2]
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows.append(cells)
            self.pos += 1
        if not rows:
            return None
        # 第二行是分隔行（| --- | --- |）
        header = rows[0]
        data_rows = []
        if len(rows) > 1 and all(re.match(r'^[-:]+$', c.strip()) for c in rows[1] if c.strip()):
            data_rows = rows[2:]
        else:
            data_rows = rows[1:]
        return {"type": "table", "header": header, "rows": data_rows}

    def _parse_list(self, ordered: bool) -> list[str]:
        items = []
        pattern = r'^\d+\.\s+' if ordered else r'^[\-\*]\s+'
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if re.match(pattern, line):
                items.append(re.sub(pattern, '', line).strip())
                self.pos += 1
            elif (line.strip() and
                  not re.match(r'^#{1,6}\s+', line) and
                  not line.strip().startswith("|") and
                  not re.match(r'^\d+[.、)]\s*', line) and
                  not re.match(r'^[-*+]\s+', line) and
                  not re.match(r'^(-{3,}|\*{3,})\s*$', line) and
                  not line.strip().startswith("<div")):
                # 列表项续行（排除新列表起始、分隔线、<div> 块，避免吞块）
                if items:
                    items[-1] += " " + line.strip()
                    self.pos += 1
                else:
                    break
            else:
                break
        return items

    def _parse_html_block(self) -> dict | None:
        lines = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            lines.append(line)
            self.pos += 1
            if "</div>" in line:
                break
        text = "\n".join(lines)
        # 提取 align 和内容
        align = "left"
        m_align = re.search(r'align="(\w+)"', text)
        if m_align:
            align = m_align.group(1)
        # 去掉 HTML 标签
        content = re.sub(r'<[^>]+>', '', text).strip()
        return {"type": "paragraph", "text": content, "align": align}


# ============================================================================
# 行内格式解析（加粗/斜体）
# ============================================================================

def parse_inline(text: str) -> list[tuple[str, dict]]:
    """解析行内格式，返回 [(text, {bold, italic}), ...]"""
    segments: list[tuple[str, dict]] = []
    pattern = r'(\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`)'
    last = 0
    for m in re.finditer(pattern, text):
        if m.start() > last:
            segments.append((text[last:m.start()], {}))
        if m.group(2):  # **bold**
            segments.append((m.group(2), {"bold": True}))
        elif m.group(3):  # *italic*
            segments.append((m.group(3), {"italic": True}))
        elif m.group(4):  # `code`
            segments.append((m.group(4), {"code": True}))
        last = m.end()
    if last < len(text):
        segments.append((text[last:], {}))
    return segments


# ============================================================================
# docx 生成
# ============================================================================

def set_run_font(run, font_spec: dict, registry: dict | None):
    """设置 run 的字体（含中文 eastAsia）。"""
    cn_font = resolve_font(font_spec.get("cn", "SimSun"), registry)
    en_font = resolve_font(font_spec.get("en", "Times New Roman"), registry)
    run.font.name = en_font
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.find(qn('w:rFonts'))
    if r_fonts is None:
        r_fonts = OxmlElement('w:rFonts')
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn('w:ascii'), en_font)
    r_fonts.set(qn('w:hAnsi'), en_font)
    r_fonts.set(qn('w:eastAsia'), cn_font)
    r_fonts.set(qn('w:cs'), en_font)


def apply_font_spec(run, spec: dict, registry: dict | None):
    """应用完整字体规格到 run。"""
    font = spec.get("font", {"cn": "SimSun", "en": "Times New Roman"})
    set_run_font(run, font, registry)
    if "size" in spec:
        run.font.size = Pt(spec["size"] / 2)  # 半磅值 -> pt
    run.font.bold = spec.get("bold", False)
    run.font.italic = spec.get("italic", False)
    if "color" in spec:
        run.font.color.rgb = RGBColor.from_string(spec["color"])


def get_font_spec_for_element(element_type: str, level: int, preset: dict) -> dict:
    """根据元素类型和级别获取字体规格。"""
    fonts = preset.get("fonts", {})
    if element_type == "heading":
        key = f"h{min(level, 3)}" if f"h{min(level, 3)}" in fonts else "h1"
        return fonts.get(key, fonts.get("body", {}))
    elif element_type == "table_header":
        return fonts.get("table_header", fonts.get("body", {}))
    elif element_type == "table_cell":
        return fonts.get("table_cell", fonts.get("body", {}))
    elif element_type == "caption":
        return fonts.get("caption", fonts.get("body", {}))
    return fonts.get("body", {})


def add_paragraph_with_format(doc, text: str, font_spec: dict, registry, align: str = "left"):
    """添加带格式的段落。"""
    p = doc.add_paragraph()
    align_map = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }
    p.alignment = align_map.get(align, WD_ALIGN_PARAGRAPH.LEFT)

    # 首行缩进
    indent = font_spec.get("indent", 0)
    if indent:
        p.paragraph_format.first_line_indent = Twips(indent)

    # 行距
    line_spacing = font_spec.get("lineSpacing", 312)
    if line_spacing:
        p.paragraph_format.line_spacing = Pt(line_spacing / 20)  # twips -> pt

    # 解析行内格式
    segments = parse_inline(text)
    for seg_text, seg_fmt in segments:
        run = p.add_run(seg_text)
        merged_spec = {**font_spec}
        if seg_fmt.get("bold"):
            merged_spec["bold"] = True
        if seg_fmt.get("italic"):
            merged_spec["italic"] = True
        apply_font_spec(run, merged_spec, registry)
    return p


def add_table_to_doc(doc, table_data: dict, preset: dict, registry):
    """添加表格到文档。"""
    header = table_data.get("header", [])
    rows = table_data.get("rows", [])
    if not header:
        return

    table = doc.add_table(rows=1 + len(rows), cols=len(header))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"

    # 表头
    header_spec = get_font_spec_for_element("table_header", 0, preset)
    for i, col in enumerate(header):
        cell = table.rows[0].cells[i]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(col)
        apply_font_spec(run, header_spec, registry)
        # 表头背景色
        bg = header_spec.get("bgColor")
        if bg:
            shading = OxmlElement('w:shd')
            shading.set(qn('w:fill'), bg)
            shading.set(qn('w:val'), 'clear')
            cell._element.get_or_add_tcPr().append(shading)

    # 数据行
    cell_spec = get_font_spec_for_element("table_cell", 0, preset)
    for r_idx, row in enumerate(rows):
        for c_idx, cell_text in enumerate(row):
            if c_idx >= len(header):
                break
            cell = table.rows[r_idx + 1].cells[c_idx]
            cell.text = ""
            p = cell.paragraphs[0]
            run = p.add_run(cell_text)
            apply_font_spec(run, cell_spec, registry)


def set_page_margin(doc, preset: dict):
    """设置页边距。"""
    page = preset.get("page", {})
    margin = page.get("margin", {})
    for section in doc.sections:
        if "top" in margin:
            section.top_margin = Twips(margin["top"])
        if "bottom" in margin:
            section.bottom_margin = Twips(margin["bottom"])
        if "left" in margin:
            section.left_margin = Twips(margin["left"])
        if "right" in margin:
            section.right_margin = Twips(margin["right"])


# ============================================================================
# 主转换函数
# ============================================================================

def markdown_to_docx(md_text: str, output_path: str, preset_id: str = "listed-disclosure") -> str:
    """把 Markdown 文本转成 docx 文件。"""
    preset = load_preset(preset_id)
    registry = load_font_registry()

    # 解析 Markdown
    parser = MarkdownParser(md_text)
    elements = parser.parse()

    # 创建文档
    doc = Document()
    set_page_margin(doc, preset)

    # 设置默认字体
    style = doc.styles['Normal']
    body_spec = preset.get("fonts", {}).get("body", {})
    font = body_spec.get("font", {"cn": "SimSun", "en": "Times New Roman"})
    cn = resolve_font(font.get("cn", "SimSun"), registry)
    en = resolve_font(font.get("en", "Times New Roman"), registry)
    style.font.name = en
    style.font.size = Pt(body_spec.get("size", 24) / 2)
    r_pr = style.element.get_or_add_rPr()
    r_fonts = r_pr.find(qn('w:rFonts'))
    if r_fonts is None:
        r_fonts = OxmlElement('w:rFonts')
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn('w:eastAsia'), cn)

    # 逐元素生成
    for elem in elements:
        if elem["type"] == "heading":
            level = elem["level"]
            spec = get_font_spec_for_element("heading", level, preset)
            add_paragraph_with_format(doc, elem["text"], spec, registry, align=spec.get("align", "left"))
        elif elem["type"] == "paragraph":
            body_spec = preset.get("fonts", {}).get("body", {})
            align = elem.get("align", body_spec.get("align", "left"))
            add_paragraph_with_format(doc, elem["text"], body_spec, registry, align=align)
        elif elem["type"] == "table":
            add_table_to_doc(doc, elem, preset, registry)
        elif elem["type"] == "list":
            body_spec = preset.get("fonts", {}).get("body", {})
            for idx, item in enumerate(elem["items"], 1):
                prefix = "• " if not elem["ordered"] else f"{idx}. "
                add_paragraph_with_format(doc, prefix + item, body_spec, registry, align="left")
        elif elem["type"] == "hr":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run("─" * 30)
            run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)

    # 保存
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_path)
    size = Path(output_path).stat().st_size
    print(f"[md2docx] ✓ Word 文档已生成: {output_path} ({size} bytes, {len(elements)} 个元素)")
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Markdown -> Word 转换")
    parser.add_argument("--input", required=True, help="输入 Markdown 文件路径")
    parser.add_argument("--output", required=True, help="输出 .docx 文件路径")
    parser.add_argument("--preset", default="listed-disclosure", help="风格预设 ID")
    args = parser.parse_args()

    if not Path(args.input).exists():
        print(f"[md2docx] ✗ 输入文件不存在: {args.input}", file=sys.stderr)
        return 1

    md_text = Path(args.input).read_text(encoding="utf-8")
    markdown_to_docx(md_text, args.output, args.preset)
    return 0


if __name__ == "__main__":
    sys.exit(main())
