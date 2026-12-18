#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTML 排版预览生成：根据模板 + 数据 + 风格预设 + 字体注册表，生成所见即所得 HTML。

使用默认 python 运行：
  python scripts/render_html_preview.py \\
      --template <template_id> --data <data.json> \\
      --output <preview.html> [--preset listed-disclosure]

打开方式：start preview.html

单位换算（Word -> CSS）：
  font size: 半磅 -> pt = size / 2
  spacing/indent/margin: twips (1/20 pt) -> pt = value / 20
"""
from __future__ import annotations

import argparse
import html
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
PRESETS_DIR = SKILL_DIR / "presets"
FONT_REGISTRY_PATH = SKILL_DIR / "fonts" / "font-registry.json"

# 变量占位符正则
DOLLAR_VAR_RE = re.compile(r"\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
BRACE_VAR_RE = re.compile(r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!\})")
# 条件块 ${var:+content}：var 有值且非空时保留 content（内层 ${var} 由普通替换处理），否则整段移除
# content 允许内层嵌套 ${var}，如 ${venue:+在 ${venue}}
COND_VAR_RE = re.compile(r"\$\{(\w+):\+((?:[^{}]|\$\{\w+\})*)\}")
# 默认值块 ${var:-content}：var 为空时回退 content
DEFAULT_VAR_RE = re.compile(r"\$\{(\w+):-((?:[^{}]|\$\{\w+\})*)\}")


# --------------------------------------------------------------------------- #
# 加载
# --------------------------------------------------------------------------- #
def load_json(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_template(template_id: str) -> dict:
    if not TEMPLATES_DIR.exists():
        raise FileNotFoundError(f"模板目录不存在: {TEMPLATES_DIR}")
    scanned = 0
    for json_path in TEMPLATES_DIR.rglob("*.json"):
        if json_path.name.startswith("_"):
            continue
        scanned += 1
        try:
            tpl = load_json(json_path)
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(tpl, dict) and tpl.get("template_id") == template_id:
            return tpl
    raise FileNotFoundError(
        f"未找到 template_id={template_id!r}（扫描 {scanned} 个模板文件）"
    )


def load_preset(preset_id: str) -> dict:
    preset_path = PRESETS_DIR / f"{preset_id}.json"
    if not preset_path.exists():
        raise FileNotFoundError(
            f"预设 {preset_id!r} 不存在: {preset_path}（可用: "
            f"{[p.stem for p in PRESETS_DIR.glob('*.json')] if PRESETS_DIR.exists() else []}）"
        )
    return load_json(preset_path)


def load_font_registry() -> dict:
    if not FONT_REGISTRY_PATH.exists():
        return {"fonts": {}}
    return load_json(FONT_REGISTRY_PATH)


# --------------------------------------------------------------------------- #
# 变量替换
# --------------------------------------------------------------------------- #
def substitute(text: str, data: dict) -> str:
    if not text:
        return text

    def fmt(val):
        if val is None:
            return ""
        if isinstance(val, (list, dict)):
            return json.dumps(val, ensure_ascii=False)
        return str(val)

    def repl_dollar(m):
        key = m.group(1)
        return fmt(data.get(key)) if key in data else m.group(0)

    def repl_brace(m):
        key = m.group(1)
        return fmt(data.get(key)) if key in data else m.group(0)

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
        return fmt(val)

    text = DEFAULT_VAR_RE.sub(repl_default, text)
    text = DOLLAR_VAR_RE.sub(repl_dollar, text)
    text = BRACE_VAR_RE.sub(repl_brace, text)
    return text


def esc(text: str, data: dict) -> str:
    """替换变量后做 HTML 转义。"""
    return html.escape(substitute(text or "", data))


# --------------------------------------------------------------------------- #
# 字体解析
# --------------------------------------------------------------------------- #
def resolve_font_family(font_cfg: dict, registry: dict) -> str:
    """根据 font 配置 {cn, en} 与 font-registry，生成 CSS font-family 字符串。"""
    fonts_registry = registry.get("fonts", {}) or {}
    names = []

    cn = (font_cfg or {}).get("cn")
    en = (font_cfg or {}).get("en")
    for requested in [cn, en]:
        if not requested:
            continue
        entry = fonts_registry.get(requested)
        if entry:
            actual = entry.get("actual", requested)
            chain = entry.get("fallback_chain", []) or []
            # actual 优先，再追加回退链中未出现过的
            names.append(actual)
            for name in chain:
                if name not in names:
                    names.append(name)
        else:
            if requested not in names:
                names.append(requested)

    # 通用兜底
    for fallback in ["serif", "sans-serif"]:
        if fallback not in names:
            names.append(fallback)

    # 引号包裹含空格的字体名
    quoted = [f'"{n}"' if (" " in n) else n for n in names]
    return ", ".join(quoted)


# --------------------------------------------------------------------------- #
# 单位换算
# --------------------------------------------------------------------------- #
def hp_to_pt(size_half_points) -> str:
    """半磅 -> pt（如 36 -> 18pt）。"""
    try:
        return f"{float(size_half_points) / 2:.1f}pt"
    except (TypeError, ValueError):
        return "12pt"


def twips_to_pt(twips) -> str:
    """twips (1/20 pt) -> pt（如 240 -> 12pt）。"""
    try:
        return f"{float(twips) / 20:.1f}pt"
    except (TypeError, ValueError):
        return "0pt"


def twips_to_pt_num(twips) -> float:
    try:
        return float(twips) / 20
    except (TypeError, ValueError):
        return 0.0


def color_to_css(color) -> str:
    """颜色 000000 -> #000000。"""
    if not color:
        return "#000000"
    s = str(color).strip().lstrip("#")
    return f"#{s}"


# --------------------------------------------------------------------------- #
# CSS 生成
# --------------------------------------------------------------------------- #
def build_css_for_element(cfg: dict, registry: dict, default_align: str = "left") -> str:
    """根据元素字体配置生成 CSS 声明字符串。"""
    if not cfg:
        return ""
    parts = []
    parts.append(f"font-family: {resolve_font_family(cfg.get('font'), registry)}")
    if "size" in cfg:
        parts.append(f"font-size: {hp_to_pt(cfg['size'])}")
    if cfg.get("bold"):
        parts.append("font-weight: bold")
    if cfg.get("italic"):
        parts.append("font-style: italic")
    if "align" in cfg:
        parts.append(f"text-align: {cfg['align']}")
    elif default_align:
        parts.append(f"text-align: {default_align}")
    if "color" in cfg:
        parts.append(f"color: {color_to_css(cfg['color'])}")
    if "bgColor" in cfg:
        parts.append(f"background-color: {color_to_css(cfg['bgColor'])}")
    if "spaceBefore" in cfg:
        parts.append(f"margin-top: {twips_to_pt(cfg['spaceBefore'])}")
    if "spaceAfter" in cfg:
        parts.append(f"margin-bottom: {twips_to_pt(cfg['spaceAfter'])}")
    if "indent" in cfg:
        parts.append(f"text-indent: {twips_to_pt(cfg['indent'])}")
    if "lineSpacing" in cfg:
        parts.append(f"line-height: {twips_to_pt(cfg['lineSpacing'])}")
    return ";\n  ".join(parts) + ";"


def merge_fonts(preset_fonts: dict, template_fonts: dict) -> dict:
    """模板 fonts 继承预设并局部覆盖。"""
    if not template_fonts:
        return preset_fonts or {}
    merged = dict(preset_fonts or {})
    for key, val in (template_fonts or {}).items():
        if key == "inherits":
            continue
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            elem = dict(merged[key])
            elem.update(val)
            merged[key] = elem
        else:
            merged[key] = val
    return merged


def merge_page(preset_page: dict, template_page: dict) -> dict:
    merged = dict(preset_page or {})
    if template_page:
        margin = dict(merged.get("margin") or {})
        margin.update(template_page.get("margin") or {})
        merged["margin"] = margin
        for k in ("header_distance", "footer_distance"):
            if k in template_page:
                merged[k] = template_page[k]
    return merged


def build_css(preset: dict, template: dict, registry: dict) -> str:
    """生成完整内联 CSS。"""
    preset_fonts = preset.get("fonts", {}) or {}
    template_fonts = template.get("fonts", {}) or {}
    fonts = merge_fonts(preset_fonts, template_fonts)

    page = merge_page(preset.get("page", {}), template.get("page", {}))
    margin = page.get("margin", {}) or {}
    margin_top = twips_to_pt(margin.get("top", 1440))
    margin_bottom = twips_to_pt(margin.get("bottom", 1440))
    margin_left = twips_to_pt(margin.get("left", 1800))
    margin_right = twips_to_pt(margin.get("right", 1800))

    css_blocks = []
    css_blocks.append(f"""@page {{
  margin: {margin_top} {margin_right} {margin_bottom} {margin_left};
}}""")
    css_blocks.append(f"""body {{
  margin: {margin_top} {margin_right} {margin_bottom} {margin_left};
  font-family: {resolve_font_family((fonts.get('body') or {}).get('font'), registry)};
  color: #000000;
}}""")
    css_blocks.append(f""".page {{ max-width: 210mm; margin: 0 auto; }}""")

    def block(selector, key, default_align="left"):
        cfg = fonts.get(key)
        if not cfg:
            return ""
        decl = build_css_for_element(cfg, registry, default_align)
        if not decl.strip(";").strip():
            return ""
        return f".{selector} {{\n  {decl}\n}}"

    css_blocks.append(block("disclosure-header", "disclosure_header", "left"))
    css_blocks.append(block("title", "title", "center"))
    css_blocks.append(block("subtitle", "subtitle", "center"))
    css_blocks.append(block("h1", "h1", "left"))
    css_blocks.append(block("h2", "h2", "left"))
    css_blocks.append(block("h3", "h3", "left"))
    css_blocks.append(block("body", "body", "justify"))
    css_blocks.append(""".body-lines {
  text-indent: 0;
}""")
    css_blocks.append(block("table-header", "table_header", "center"))
    css_blocks.append(block("table-cell", "table_cell", "left"))
    css_blocks.append(block("caption", "caption", "center"))
    css_blocks.append(block("signature", "signature", "right"))
    css_blocks.append(block("disclosure-footer", "disclosure_footer", "center"))

    css_blocks.append("""table {
  border-collapse: collapse;
  width: 100%;
  margin: 8pt 0;
}
table th, table td {
  border: 1px solid #000;
  padding: 4pt 6pt;
  vertical-align: top;
}""")

    return "\n\n".join(b for b in css_blocks if b)


# --------------------------------------------------------------------------- #
# HTML 渲染
# --------------------------------------------------------------------------- #
def render_table_html(table: dict, data: dict) -> str:
    cols = table.get("columns", []) or []
    caption = table.get("caption")
    rows_static = table.get("rows", []) or []
    rows_template = table.get("rows_template")

    rows = []
    for row in rows_static:
        rows.append([substitute(str(c), data) for c in row])
    if rows_template:
        m = DOLLAR_VAR_RE.search(rows_template)
        if m:
            val = data.get(m.group(1))
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, list):
                        rows.append([substitute(str(c), data) for c in item])
                    elif isinstance(item, dict):
                        # 不在此处转义：统一由下方 <td> 的 html.escape 处理，否则 & 会变成 &amp;amp;
                        rows.append([str(item.get(c, "")) for c in cols])

    if not cols and rows:
        cols = [f"列{i+1}" for i in range(len(rows[0]))]

    parts = []
    if caption:
        parts.append(f'<div class="caption">{esc(caption, data)}</div>')
    parts.append('<table>')
    if cols:
        parts.append("<thead><tr>")
        for c in cols:
            parts.append(f'<th class="table-header">{html.escape(str(c))}</th>')
        parts.append("</tr></thead>")
    if rows:
        parts.append("<tbody>")
        for row in rows:
            while len(row) < len(cols):
                row.append("")
            row = row[: len(cols)]
            parts.append("<tr>")
            for cell in row:
                parts.append(f'<td class="table-cell">{html.escape(str(cell))}</td>')
            parts.append("</tr>")
        parts.append("</tbody>")
    parts.append("</table>")
    return "\n".join(parts)


def render_section_html(section: dict, data: dict, depth: int = 2) -> str:
    parts = []
    heading = section.get("heading", "")
    # 层级：以模板 section.level 为准，缺省按递归深度兜底（depth 2 -> H2）
    level = section.get("level")
    if isinstance(level, int):
        level = f"H{level}"
    if not level:
        level = f"H{min(depth, 4)}"

    if heading:
        # 编号：仅当模板显式提供 numbering 时才加前缀
        prefix = section.get("numbering")
        full_heading = (prefix + " " + heading).strip() if prefix else heading
        cls = {"H1": "h1", "H2": "h2", "H3": "h3", "H4": "h3"}.get(level, "h2")
        parts.append(f'<{level.lower()} class="{cls}">{html.escape(substitute(full_heading, data))}</{level.lower()}>')

    body = section.get("body")
    if body:
        body_text = substitute(body, data)
        # 多段落：按空行分段
        for para in re.split(r"\n\s*\n", body_text):
            para = para.strip()
            if para:
                # 段内换行保留；字段/编号型多行块不沿用普通段落的首行缩进。
                para_html = html.escape(para).replace("\n", "<br>")
                para_class = "body body-lines" if "\n" in para else "body"
                parts.append(f'<p class="{para_class}">{para_html}</p>')

    table = section.get("table")
    if table:
        parts.append(render_table_html(table, data))

    chart = section.get("chart")
    if chart:
        title = chart.get("title", "图表")
        ctype = chart.get("type", "bar")
        parts.append(
            f'<p class="caption">【图表：{esc(title, data)}（{ctype}）】</p>'
        )

    for sub in (section.get("subsections") or []):
        parts.append(render_section_html(sub, data, depth + 1))

    return "\n".join(p for p in parts if p)


def render_html(template: dict, data: dict, preset: dict, registry: dict, editable: bool = False) -> str:
    structure = template.get("structure", {}) or {}
    css = build_css(preset, template, registry)

    body_parts = []

    # 披露头：模板层优先，缺失时回退到预设层
    disclosure = structure.get("disclosure_header") or preset.get("disclosure_header") or {}
    if disclosure.get("enabled"):
        text_tpl = disclosure.get("text_template", "")
        if text_tpl:
            body_parts.append(
                f'<div class="disclosure-header">{esc(text_tpl, data)}</div>'
            )
            body_parts.append("<hr>")

    # 标题
    title_obj = structure.get("title") or {}
    if title_obj.get("text"):
        body_parts.append(
            f'<h1 class="title">{esc(title_obj["text"], data)}</h1>'
        )

    # 副标题
    subtitle_obj = structure.get("subtitle") or {}
    if subtitle_obj.get("text"):
        body_parts.append(
            f'<h2 class="subtitle">{esc(subtitle_obj["text"], data)}</h2>'
        )

    # 章节
    for section in (structure.get("sections") or []):
        body_parts.append(render_section_html(section, data, depth=2))

    # 落款
    signature = structure.get("signature") or {}
    if signature.get("text_template"):
        sig_text = substitute(signature["text_template"], data)
        sig_html = html.escape(sig_text).replace("\n", "<br>")
        body_parts.append(f'<div class="signature">{sig_html}</div>')

    # 披露页脚
    footer_cfg = (preset.get("fonts") or {}).get("disclosure_footer")
    if footer_cfg:
        body_parts.append('<div class="disclosure-footer">— 本公告全文完 —</div>')

    body_html = "\n".join(body_parts)
    name_cn = template.get("name_cn", "公告预览")
    title_text = html.escape(name_cn)

    # 编辑模式工具栏
    editable_attr = ' contenteditable="true"' if editable else ""
    edit_toolbar = ""
    if editable:
        edit_toolbar = """
  <div id="edit-toolbar" style="position:sticky;top:0;z-index:9999;background:#1F4E79;color:#fff;padding:10px 20px;margin-bottom:16px;font-family:'Microsoft YaHei',Arial,sans-serif;font-size:14px;box-shadow:0 2px 8px rgba(0,0,0,0.3);">
    <span style="font-weight:bold;">✏️ 编辑模式</span>
    <span style="margin-left:15px;opacity:0.8;">直接在页面上点击编辑文字、表格内容</span>
    <button onclick="exportEdited()" style="float:right;background:#fff;color:#1F4E79;border:none;padding:6px 18px;border-radius:4px;cursor:pointer;font-weight:bold;font-size:13px;">📥 导出修改后的 HTML</button>
    <button onclick="exportMarkdown()" style="float:right;margin-right:10px;background:transparent;color:#fff;border:1px solid #fff;padding:5px 15px;border-radius:4px;cursor:pointer;font-size:13px;">📝 导出 Markdown</button>
  </div>
  <script>
  function exportEdited(){
    var clone = document.documentElement.cloneNode(true);
    var toolbar = clone.querySelector('#edit-toolbar');
    if(toolbar) toolbar.remove();
    clone.querySelector('.page').removeAttribute('contenteditable');
    var html = '<!DOCTYPE html>\\n' + clone.outerHTML;
    var blob = new Blob([html], {type:'text/html;charset=utf-8'});
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'edited_announcement.html';
    a.click();
  }
  function exportMarkdown(){
    var page = document.querySelector('.page');
    var md = htmlToMarkdown(page);
    var blob = new Blob([md], {type:'text/markdown;charset=utf-8'});
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'edited_announcement.md';
    a.click();
  }
  function htmlToMarkdown(root){
    var lines = [];
    for(var el of root.children){
      var tag = el.tagName.toLowerCase();
      var text = el.innerText.trim();
      if(!text && tag !== 'hr' && tag !== 'table') continue;
      if(tag === 'h1') lines.push('# ' + text);
      else if(tag === 'h2') lines.push('## ' + text);
      else if(tag === 'h3') lines.push('### ' + text);
      else if(tag === 'h4') lines.push('#### ' + text);
      else if(tag === 'hr') lines.push('---');
      else if(tag === 'table'){
        var rows = el.querySelectorAll('tr');
        var mdRows = [];
        for(var r of rows){
          var cells = r.querySelectorAll('th,td');
          var cellsText = Array.from(cells).map(c => c.innerText.trim());
          mdRows.push('| ' + cellsText.join(' | ') + ' |');
        }
        if(mdRows.length > 0){
          lines.push(mdRows[0]);
          var sep = '| ' + Array(mdRows[0].split('|').length - 2).fill('---').join(' | ') + ' |';
          lines.push(sep);
          for(var i=1; i<mdRows.length; i++) lines.push(mdRows[i]);
        }
      }
      else if(tag === 'ul'){
        for(var li of el.querySelectorAll('li')) lines.push('- ' + li.innerText.trim());
      }
      else if(tag === 'ol'){
        var idx = 1;
        for(var li of el.querySelectorAll('li')) lines.push(idx++ + '. ' + li.innerText.trim());
      }
      else if(tag === 'div' && el.className === 'signature'){
        lines.push('<div align="right">\\n' + text.replace(/\\n/g,'  \\n') + '\\n</div>');
      }
      else lines.push(text);
      lines.push('');
    }
    return lines.join('\\n');
  }
  </script>"""

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title_text}</title>
  <style>
{css}
  </style>
</head>
<body>
{edit_toolbar}
  <div class="page"{editable_attr}>
{body_html}
  </div>
</body>
</html>
"""
    return html_doc


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="根据模板 + 数据 + 风格预设生成 HTML 排版预览",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--template", default="",
                        help="模板 ID（template_id）")
    parser.add_argument("--data", default="", help="用户数据 JSON 路径")
    parser.add_argument("--output", default="", help="输出 HTML 文件路径")
    parser.add_argument("--preset", default="listed-disclosure",
                        help="风格预设 ID，默认 listed-disclosure")
    parser.add_argument("--editable", action="store_true",
                        help="生成可编辑 HTML（contenteditable + 导出按钮），用于预览修改后导出")
    return parser


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.template:
        parser.error("缺少 --template 参数")
    if not args.data:
        parser.error("缺少 --data 参数")
    if not args.output:
        parser.error("缺少 --output 参数")

    try:
        template = load_template(args.template)
        data = load_json(Path(args.data))
        preset = load_preset(args.preset)
        registry = load_font_registry()
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if not isinstance(data, dict):
        print(f"[ERROR] 数据文件必须是 JSON 对象", file=sys.stderr)
        return 2

    try:
        html_doc = render_html(template, data, preset, registry, editable=args.editable)
    except Exception as exc:
        print(f"[ERROR] 渲染失败: {exc}", file=sys.stderr)
        return 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_doc)

    print(f"[OK] HTML 预览已生成: {output_path}", file=sys.stderr)
    print(f"[OK] 打开方式: start \"{output_path}\"", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
