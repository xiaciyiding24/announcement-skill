#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Word / PDF 文档级审核（格式错误 + 乱码 + 元数据残留）。

对 .docx / .pdf 成品公告做文档层面的检查，与 audit_announcement.py 的内容规则互补：

- Word（DOC-101~114）：字体/字号/缩进/行距一致性、修订痕迹、批注残留、标题跳级、
  表格异常、页眉页脚、中英文字体分离、文档属性残留、正文乱码、失效超链接
- PDF （DOC-201~210）：无文本层、字体未嵌入、字形未映射(cid)、页面尺寸/旋转不一致、
  空白页、乱码率、页码连续性、加密受限、元数据残留

用法：
    python audit_document.py --input <file.docx|file.pdf>
        [--preset <预设id>] [--output <报告.json>]

也导出 extract_text_and_issues(path) 供 audit_announcement.py 复用，实现
`audit_announcement.py --input x.docx` 的自动路由。

退出码：0 = 无错误级问题，1 = 存在错误级问题，2 = 参数/文件错误。

依赖（均为延迟导入，缺失时降级不崩）：
    python-docx  → .docx 解析
    PyMuPDF(fitz)→ .pdf 解析
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR  # noqa: E402
import text_quality as tq  # noqa: E402

PRESETS_DIR = SKILL_DIR / "presets"

SEV_ERROR = "错误"
SEV_WARN = "警告"
SEV_INFO = "建议"

GROUP_DOC = "文档格式"

# ---- 阈值 ----
MAX_BODY_FONTS = 3          # 正文允许的 eastAsia 字体种类上限
MAX_BODY_SIZES = 3          # 正文允许的字号种类上限
MAX_EMPTY_RUN = 2           # 允许的连续空段落数
PDF_TEXT_MIN_CHARS = 50     # 每页低于此字符数视作无文本层
PDF_MOJIBAKE_RATIO = 0.02   # PDF 提取文本乱码率告警阈值
MAX_LINE_SPACINGS = 3       # 正文允许的行距种类上限

# PDF 标准 14 号字体：所有阅读器内置，不嵌入也不会显示异常，不计入 DOC-202
PDF_BASE14 = (
    "helvetica", "courier", "times", "symbol", "zapfdingbats",
    "arial", "timesnewroman", "couriernew",
)


def _is_base14(basefont: str) -> bool:
    """判断字体是否属于 PDF 标准 14 号字体（去掉子集前缀与样式后缀后比对）。"""
    name = re.sub(r"^[A-Z]{6}\+", "", str(basefont))          # 去子集前缀 ABCDEF+
    name = re.sub(r"[-,](?:Bold|Italic|Oblique|Roman|BoldItalic|MT|PS)+$", "", name, flags=re.I)
    key = re.sub(r"[^a-z]", "", name.lower())
    return any(key.startswith(b) for b in PDF_BASE14)


def make_issue(rule_id, severity, line, message, suggestion="", basis="", group=GROUP_DOC):
    return {
        "rule_id": rule_id,
        "severity": severity,
        "line": line,
        "message": message,
        "suggestion": suggestion,
        "basis": basis,
        "group": group,
    }


def _fmt_counts(counter: dict) -> str:
    """把 {值: 次数} 渲染为 『A×3、B×1』。"""
    items = sorted(counter.items(), key=lambda kv: -kv[1])
    return "、".join(f"{k}×{v}" for k, v in items)


# =========================================================================== #
# Word (.docx)
# =========================================================================== #

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _load_docx(path: Path):
    """延迟导入 python-docx 并打开文档，失败返回 (None, 提示)。"""
    try:
        import docx  # noqa: WPS433
    except Exception as exc:  # pragma: no cover - 依赖环境
        return None, f"python-docx 未安装，无法审核 Word 格式（pip install python-docx）：{exc}"
    try:
        return docx.Document(str(path)), ""
    except Exception as exc:
        return None, f"Word 文档打开失败（可能已损坏或非 docx 格式）：{exc}"


def _para_style_name(para) -> str:
    try:
        return para.style.name or ""
    except Exception:
        return ""


def _heading_level(style_name: str) -> int | None:
    """从样式名解析标题层级，非标题返回 None。"""
    if not style_name:
        return None
    m = re.match(r"^\s*(?:Heading|标题)\s*(\d+)\s*$", style_name)
    if m:
        return int(m.group(1))
    return None


def _run_east_asia(run) -> str | None:
    """读取 run 的 eastAsia 字体名。"""
    try:
        rpr = run._element.rPr
        if rpr is None:
            return None
        fonts = rpr.find(f"{W_NS}rFonts")
        if fonts is None:
            return None
        return fonts.get(f"{W_NS}eastAsia")
    except Exception:
        return None


def _run_ascii(run) -> str | None:
    try:
        rpr = run._element.rPr
        if rpr is None:
            return None
        fonts = rpr.find(f"{W_NS}rFonts")
        if fonts is None:
            return None
        return fonts.get(f"{W_NS}ascii")
    except Exception:
        return None


def _has_cjk(text: str) -> bool:
    return any(tq.is_cjk(c) and "一" <= c <= "鿿" for c in text)


def audit_docx(path: Path, preset: dict | None = None) -> tuple[str, list[dict], dict]:
    """审核 Word 文档，返回 (提取的纯文本, 问题列表, 元信息)。"""
    issues: list[dict] = []
    meta: dict = {"格式": "docx"}

    doc, err = _load_docx(path)
    if doc is None:
        issues.append(make_issue(
            "DOC-100", SEV_WARN, None, err,
            suggestion="安装 python-docx 后重试，或改用 .md/.txt 输入做内容审核",
            basis="文档解析依赖缺失"))
        return "", issues, meta

    paras = list(doc.paragraphs)
    text_lines = [p.text for p in paras]
    full_text = "\n".join(text_lines)
    meta["段落数"] = len(paras)
    meta["表格数"] = len(doc.tables)
    meta["字数"] = len(re.sub(r"\s", "", full_text))

    # ---- 收集正文段落的排版特征 ----
    body_fonts: dict[str, int] = {}
    body_sizes: dict[str, int] = {}
    indents: dict[str, int] = {}
    spacings: dict[str, int] = {}
    ascii_only_lines: list[int] = []
    empty_run = 0
    max_empty_run = 0
    empty_run_line = None

    for idx, para in enumerate(paras, 1):
        style = _para_style_name(para)
        is_heading = _heading_level(style) is not None
        txt = para.text.strip()

        # 连续空段落统计
        if not txt:
            empty_run += 1
            if empty_run > max_empty_run:
                max_empty_run = empty_run
                empty_run_line = idx
            continue
        empty_run = 0

        if is_heading:
            continue  # 标题不纳入正文一致性统计

        for run in para.runs:
            if not run.text.strip():
                continue
            ea = _run_east_asia(run)
            if ea:
                body_fonts[ea] = body_fonts.get(ea, 0) + 1
            asc = _run_ascii(run)
            # DOC-111：含中文却只设了 ascii 字体，未设 eastAsia
            if _has_cjk(run.text) and asc and not ea:
                ascii_only_lines.append(idx)
            try:
                if run.font.size is not None:
                    key = f"{run.font.size.pt:g}pt"
                    body_sizes[key] = body_sizes.get(key, 0) + 1
            except Exception:
                pass

        pf = para.paragraph_format
        try:
            fi = pf.first_line_indent
            key = "无缩进" if fi is None or fi == 0 else f"{fi.pt:g}pt"
            indents[key] = indents.get(key, 0) + 1
        except Exception:
            pass
        try:
            ls = pf.line_spacing
            if ls is not None:
                key = f"{float(ls):g}"
                spacings[key] = spacings.get(key, 0) + 1
        except Exception:
            pass

    # ---- DOC-101 正文字体种类过多 ----
    if len(body_fonts) > MAX_BODY_FONTS:
        issues.append(make_issue(
            "DOC-101", SEV_WARN, None,
            f"正文中文字体不统一，共 {len(body_fonts)} 种：{_fmt_counts(body_fonts)}",
            suggestion="统一正文中文字体（如宋体 SimSun），标题另设黑体",
            basis="同一公告正文应保持字体统一，避免拼接痕迹"))

    # ---- DOC-102 正文字号不统一 ----
    if len(body_sizes) > MAX_BODY_SIZES:
        issues.append(make_issue(
            "DOC-102", SEV_WARN, None,
            f"正文字号不统一，共 {len(body_sizes)} 种：{_fmt_counts(body_sizes)}",
            suggestion="统一正文字号（披露类公告常用小四/12pt）",
            basis="正文字号应保持一致"))

    # ---- DOC-103 首行缩进不统一 ----
    if len(indents) > 1 and sum(indents.values()) >= 4:
        issues.append(make_issue(
            "DOC-103", SEV_WARN, None,
            f"正文首行缩进不统一：{_fmt_counts(indents)}",
            suggestion="正文段落统一首行缩进 2 字符",
            basis="中文公文正文段落应统一首行缩进两字符"))

    # ---- DOC-110 行距混乱 ----
    if len(spacings) > MAX_LINE_SPACINGS:
        issues.append(make_issue(
            "DOC-110", SEV_WARN, None,
            f"正文行距不统一，共 {len(spacings)} 种：{_fmt_counts(spacings)}",
            suggestion="统一正文行距",
            basis="正文行距应保持一致"))

    # ---- DOC-104 连续空段落 ----
    if max_empty_run > MAX_EMPTY_RUN:
        issues.append(make_issue(
            "DOC-104", SEV_INFO, empty_run_line,
            f"存在连续 {max_empty_run} 个空段落",
            suggestion="删除多余空段落，改用段前段后间距控制排版",
            basis="不应以连续空段落调节版式"))

    # ---- DOC-111 中英文字体分离缺失 ----
    if ascii_only_lines:
        issues.append(make_issue(
            "DOC-111", SEV_WARN, ascii_only_lines[0],
            f"{len(ascii_only_lines)} 处中文文本只设置了西文(ascii)字体、未设置中文(eastAsia)字体",
            suggestion="为含中文的 run 同时设置 eastAsia 字体，避免换机器后中文回退为默认字体",
            basis="Word 中文需通过 rFonts 的 eastAsia 属性指定，否则跨机器显示可能变形"))

    # ---- DOC-105 / DOC-106 修订痕迹与批注（直读 XML）----
    issues.extend(_audit_docx_xml(path))

    # ---- DOC-107 标题层级跳级 ----
    prev_level = 0
    for idx, para in enumerate(paras, 1):
        lvl = _heading_level(_para_style_name(para))
        if lvl is None:
            continue
        if prev_level and lvl > prev_level + 1:
            issues.append(make_issue(
                "DOC-107", SEV_WARN, idx,
                f"标题层级跳级：由 {prev_level} 级直接跳到 {lvl} 级（『{para.text.strip()[:30]}』）",
                suggestion=f"补充 {prev_level + 1} 级标题，或将本行降为 {prev_level + 1} 级",
                basis="标题层级应逐级递进，不得跳级"))
        prev_level = lvl

    # ---- DOC-108 表格异常 ----
    for t_idx, table in enumerate(doc.tables, 1):
        rows = table.rows
        if not rows:
            issues.append(make_issue(
                "DOC-108", SEV_WARN, None, f"第 {t_idx} 个表格为空表（无数据行）",
                suggestion="删除空表或补充内容", basis="公告不应含空表格"))
            continue
        col_counts = {len(r.cells) for r in rows}
        if len(col_counts) > 1:
            issues.append(make_issue(
                "DOC-108", SEV_WARN, None,
                f"第 {t_idx} 个表格各行列数不一致：{sorted(col_counts)}",
                suggestion="检查表格合并单元格是否正确",
                basis="表格各行列数应一致（合并单元格除外）"))
        all_empty = all(not c.text.strip() for r in rows for c in r.cells)
        if all_empty:
            issues.append(make_issue(
                "DOC-108", SEV_WARN, None, f"第 {t_idx} 个表格所有单元格均为空",
                suggestion="补充表格内容或删除该表",
                basis="公告不应含全空表格"))

    # ---- DOC-109 页眉页脚 ----
    try:
        has_hf = False
        for section in doc.sections:
            if section.header is not None and any(p.text.strip() for p in section.header.paragraphs):
                has_hf = True
            if section.footer is not None and any(p.text.strip() for p in section.footer.paragraphs):
                has_hf = True
        if not has_hf:
            issues.append(make_issue(
                "DOC-109", SEV_INFO, None, "文档未设置页眉或页脚（无页码）",
                suggestion="多页公告建议在页脚添加页码",
                basis="多页正式文书宜标注页码便于核对"))
    except Exception:
        pass

    # ---- DOC-112 文档属性残留 ----
    try:
        cp = doc.core_properties
        suspicious = []
        if cp.title and re.match(r"^\s*(文档\d*|Document\d*|未命名|Untitled)\s*$", str(cp.title)):
            suspicious.append(f"标题『{cp.title}』")
        if cp.author and str(cp.author).strip() and re.search(
                r"(模板|template|admin|user|Administrator|WPS_?\w*|测试)", str(cp.author), re.I):
            suspicious.append(f"作者『{cp.author}』")
        if suspicious:
            issues.append(make_issue(
                "DOC-112", SEV_INFO, None,
                "文档属性疑似残留模板信息：" + "、".join(suspicious),
                suggestion="在 Word『文件-信息-属性』中清理作者/标题等属性",
                basis="对外文件应清理内部文档属性，避免泄露编制信息"))
    except Exception:
        pass

    # ---- DOC-113 正文乱码 ----
    issues.extend(_mojibake_issues(full_text, "DOC-113"))

    # ---- DOC-114 超链接异常 ----
    issues.extend(_audit_docx_hyperlinks(path))

    # ---- DOC-116 图片异常 ----
    issues.extend(_audit_docx_images(path))

    # ---- 预设比对（可选）----
    if preset:
        issues.extend(_compare_with_preset(body_fonts, body_sizes, preset))

    return full_text, issues, meta


def _audit_docx_xml(path: Path) -> list[dict]:
    """直读 docx 内部 XML 检查修订痕迹（DOC-105）与批注（DOC-106）。"""
    issues: list[dict] = []
    try:
        with zipfile.ZipFile(str(path)) as zf:
            names = set(zf.namelist())
            # DOC-105 修订痕迹
            if "word/document.xml" in names:
                xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
                marks = {
                    "插入修订(w:ins)": len(re.findall(r"<w:ins[\s>]", xml)),
                    "删除修订(w:del)": len(re.findall(r"<w:del[\s>]", xml)),
                    "移动修订(w:moveFrom)": len(re.findall(r"<w:moveFrom[\s>]", xml)),
                    "格式修订(w:pPrChange)": len(re.findall(r"<w:pPrChange[\s>]", xml)),
                }
                hit = {k: v for k, v in marks.items() if v}
                if hit:
                    issues.append(make_issue(
                        "DOC-105", SEV_ERROR, None,
                        "文档残留未接受的修订痕迹：" + "、".join(f"{k} {v} 处" for k, v in hit.items()),
                        suggestion="在 Word『审阅』选项卡中『接受所有修订』后重新保存",
                        basis="对外披露文件不得残留修订标记"))
            # DOC-106 批注
            if "word/comments.xml" in names:
                cx = zf.read("word/comments.xml").decode("utf-8", errors="replace")
                n = len(re.findall(r"<w:comment[\s>]", cx))
                if n:
                    issues.append(make_issue(
                        "DOC-106", SEV_ERROR, None,
                        f"文档残留 {n} 条未删除的批注",
                        suggestion="在 Word『审阅』选项卡中删除全部批注后重新保存",
                        basis="对外披露文件不得残留内部批注"))
    except (zipfile.BadZipFile, KeyError, OSError):
        pass
    return issues


def _audit_docx_hyperlinks(path: Path) -> list[dict]:
    """DOC-114：检查超链接是否指向本地路径或占位地址。"""
    issues: list[dict] = []
    try:
        with zipfile.ZipFile(str(path)) as zf:
            rel_name = "word/_rels/document.xml.rels"
            if rel_name not in zf.namelist():
                return issues
            xml = zf.read(rel_name).decode("utf-8", errors="replace")
            for m in re.finditer(r'Target="([^"]+)"[^>]*TargetMode="External"', xml):
                target = m.group(1)
                bad = None
                if target.lower().startswith("file:///") or re.match(r"^[A-Za-z]:[\\/]", target):
                    bad = "指向本地文件路径"
                elif re.search(r"(example\.com|localhost|127\.0\.0\.1|待补充|xxx)", target, re.I):
                    bad = "为占位地址"
                if bad:
                    issues.append(make_issue(
                        "DOC-114", SEV_WARN, None,
                        f"超链接{bad}：{target[:80]}",
                        suggestion="替换为对外可访问的正式链接，或删除该超链接",
                        basis="对外文件中的超链接应可被外部访问"))
    except (zipfile.BadZipFile, KeyError, OSError):
        pass
    return issues


def _audit_docx_images(path: Path) -> list[dict]:
    """DOC-116：检查 docx 中的图片质量（低分辨率/异常尺寸/缺替代文本）。"""
    issues: list[dict] = []
    try:
        with zipfile.ZipFile(str(path)) as zf:
            # 检查是否有明显过小的图片（< 1KB，可能损坏或低质量）
            img_exts = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif', '.webp')
            small_imgs = []
            for name in zf.namelist():
                lower = name.lower()
                if lower.startswith('word/media/') and any(lower.endswith(ext) for ext in img_exts):
                    info = zf.getinfo(name)
                    if info.file_size < 1024:
                        small_imgs.append((name, info.file_size))
            if small_imgs:
                detail = '、'.join(f'{n.split("/")[-1]}({s}B)' for n, s in small_imgs[:5])
                if len(small_imgs) > 5:
                    detail += f' 等共 {len(small_imgs)} 张'
                issues.append(make_issue(
                    "DOC-116", SEV_WARN, None,
                    f"存在 {len(small_imgs)} 张异常小的图片（文件 < 1KB，可能损坏或分辨率极低）：{detail}",
                    suggestion="检查低分辨率图片是否为占位图，替换为清晰正式版本",
                    basis="正式公告中的图片应具备足够清晰度，便于阅读与打印"))
    except (zipfile.BadZipFile, KeyError, OSError):
        pass
    return issues


def _compare_with_preset(body_fonts: dict, body_sizes: dict, preset: dict) -> list[dict]:
    """DOC-115：与风格预设比对正文字体/字号（仅在 --preset 时启用）。"""
    issues: list[dict] = []
    body_spec = (preset.get("fonts") or {}).get("body") or {}
    want_cn = ((body_spec.get("font") or {}).get("cn") or "").strip()
    want_size_half = body_spec.get("size")
    if want_cn and body_fonts:
        actual = set(body_fonts)
        if want_cn not in actual:
            issues.append(make_issue(
                "DOC-115", SEV_WARN, None,
                f"正文中文字体为 {'、'.join(sorted(actual))}，与预设 "
                f"{preset.get('preset_id', '?')} 要求的 {want_cn} 不符",
                suggestion=f"将正文中文字体改为 {want_cn}",
                basis=f"风格预设 {preset.get('preset_id', '?')} 规定正文字体为 {want_cn}"))
    if want_size_half and body_sizes:
        want_pt = f"{want_size_half / 2:g}pt"
        if want_pt not in body_sizes:
            issues.append(make_issue(
                "DOC-115", SEV_WARN, None,
                f"正文字号为 {'、'.join(sorted(body_sizes))}，与预设要求的 {want_pt} 不符",
                suggestion=f"将正文字号改为 {want_pt}",
                basis=f"风格预设 {preset.get('preset_id', '?')} 规定正文字号为 {want_pt}"))
    return issues


# =========================================================================== #
# PDF
# =========================================================================== #

def _load_pdf(path: Path):
    """延迟导入 fitz 并打开 PDF，失败返回 (None, 提示)。"""
    try:
        import fitz  # noqa: WPS433
    except Exception as exc:  # pragma: no cover - 依赖环境
        return None, (f"PyMuPDF(fitz) 未安装，无法审核 PDF 格式："
                      f"请用系统 Python 3.11 运行或 pip install PyMuPDF（{exc}）")
    try:
        return fitz.open(str(path)), ""
    except Exception as exc:
        return None, f"PDF 打开失败（可能已损坏或加密）：{exc}"


def audit_pdf(path: Path) -> tuple[str, list[dict], dict]:
    """审核 PDF 文档，返回 (提取的纯文本, 问题列表, 元信息)。"""
    issues: list[dict] = []
    meta: dict = {"格式": "pdf"}

    doc, err = _load_pdf(path)
    if doc is None:
        issues.append(make_issue(
            "DOC-200", SEV_WARN, None, err,
            suggestion="安装 PyMuPDF 后重试，或先用 parse_pdf.py 解析为 JSON 再审核",
            basis="文档解析依赖缺失"))
        return "", issues, meta

    try:
        page_count = len(doc)
        meta["页数"] = page_count

        # ---- DOC-209 加密/权限受限 ----
        if getattr(doc, "is_encrypted", False):
            issues.append(make_issue(
                "DOC-209", SEV_WARN, None, "PDF 已加密或设置了权限限制",
                suggestion="解除加密后再对外发布，避免接收方无法打印或复制",
                basis="对外披露的 PDF 通常不应设置访问限制"))

        texts: list[str] = []
        sizes: set[tuple[int, int]] = set()
        rotations: set[int] = set()
        blank_pages: list[int] = []
        unembedded: dict[str, int] = {}

        for i in range(page_count):
            page = doc[i]
            txt = page.get_text("text") or ""
            texts.append(txt)

            if len(txt.strip()) < 5:
                blank_pages.append(i + 1)

            try:
                rect = page.rect
                sizes.add((round(rect.width), round(rect.height)))
            except Exception:
                pass
            try:
                rotations.add(int(page.rotation))
            except Exception:
                pass

            # DOC-202 字体未嵌入
            try:
                for f in page.get_fonts(full=True):
                    # (xref, ext, type, basefont, name, encoding, referencer)
                    ext = f[1] if len(f) > 1 else ""
                    basefont = f[3] if len(f) > 3 else "?"
                    if _is_base14(basefont):
                        continue          # 标准 14 号字体无需嵌入
                    if not ext or ext in ("n/a", "none"):
                        unembedded[str(basefont)] = unembedded.get(str(basefont), 0) + 1
            except Exception:
                pass

        full_text = "\n".join(texts)
        meta["字数"] = len(re.sub(r"\s", "", full_text))

        # ---- DOC-201 无文本层 ----
        total_chars = len(full_text.strip())
        if page_count and total_chars < PDF_TEXT_MIN_CHARS * page_count * 0.2:
            issues.append(make_issue(
                "DOC-201", SEV_ERROR, None,
                f"PDF 几乎无文本层（{page_count} 页共提取 {total_chars} 字符），疑似扫描件",
                suggestion="先用 scripts/parse_pdf.py 做 OCR 提取文字后再审核内容",
                basis="扫描件无法直接做内容审核，且不利于监管检索"))

        # ---- DOC-202 字体未嵌入 ----
        if unembedded:
            names = "、".join(sorted(unembedded)[:5])
            issues.append(make_issue(
                "DOC-202", SEV_WARN, None,
                f"存在未嵌入的字体（{len(unembedded)} 种）：{names}",
                suggestion="导出 PDF 时勾选『嵌入所有字体』，否则在未装该字体的机器上可能显示为方框或替代字体",
                basis="PDF/A 与信息披露规范要求字体嵌入以保证跨设备一致显示"))

        # ---- DOC-203 字形未映射 ----
        cids = re.findall(r"\(cid:\d+\)", full_text)
        if cids:
            issues.append(make_issue(
                "DOC-203", SEV_ERROR, None,
                f"提取文本含 {len(cids)} 处未映射字形 (cid:NNN)，文字无法被正确复制或检索",
                suggestion="重新导出 PDF 并嵌入完整字体（含 ToUnicode 映射表）",
                basis="字形未映射会导致监管检索与复制取字全部失效"))

        # ---- DOC-204 页面尺寸不一致 ----
        if len(sizes) > 1:
            issues.append(make_issue(
                "DOC-204", SEV_WARN, None,
                f"各页页面尺寸不一致：{sorted(sizes)}",
                suggestion="统一页面尺寸（正式公告通常为 A4）",
                basis="正式文件各页纸张规格应统一"))

        # ---- DOC-205 页面旋转不统一 ----
        if len(rotations) > 1 or (rotations and rotations != {0}):
            issues.append(make_issue(
                "DOC-205", SEV_WARN, None,
                f"存在非正向或不一致的页面旋转角度：{sorted(rotations)}",
                suggestion="将所有页面旋转角度归零",
                basis="页面方向应统一为正向，便于阅读与打印"))

        # ---- DOC-206 空白页 ----
        if blank_pages:
            issues.append(make_issue(
                "DOC-206", SEV_INFO, None,
                f"存在 {len(blank_pages)} 个空白页：第 {'、'.join(map(str, blank_pages[:10]))} 页",
                suggestion="删除空白页",
                basis="正式发布文件不应含空白页"))

        # ---- DOC-207 乱码率 ----
        ratio = tq.mojibake_ratio(full_text)
        if ratio > PDF_MOJIBAKE_RATIO:
            issues.append(make_issue(
                "DOC-207", SEV_ERROR, None,
                f"PDF 提取文本乱码率 {ratio:.1%}，超过阈值 {PDF_MOJIBAKE_RATIO:.0%}",
                suggestion="检查生成 PDF 时的字体嵌入与编码设置，重新导出",
                basis="乱码将导致公告内容无法被正确阅读与检索"))
        issues.extend(_mojibake_issues(full_text, "DOC-207"))

        # ---- DOC-208 页码连续性 ----
        issues.extend(_check_pdf_page_numbers(texts))

        # ---- DOC-210 元数据残留 ----
        try:

            md = doc.metadata or {}
            meta["标题"] = md.get("title", "")
            meta["作者"] = md.get("author", "")
            sus = []
            title = str(md.get("title") or "")
            if re.search(r"^\s*(Microsoft Word\s*-|文档\d*|Document\d*|未命名|Untitled)", title, re.I):
                sus.append(f"标题『{title[:40]}』")
            author = str(md.get("author") or "")
            if author and re.search(r"(模板|template|admin|Administrator|测试)", author, re.I):
                sus.append(f"作者『{author[:30]}』")
            if sus:
                issues.append(make_issue(
                    "DOC-210", SEV_INFO, None,
                    "PDF 元数据疑似残留编制信息：" + "、".join(sus),
                    suggestion="导出前清理文档属性中的标题与作者",
                    basis="对外文件应清理内部编制信息"))
        except Exception:
            pass

        # ---- DOC-211 图片异常 ----
        try:
            img_count = 0
            small_img_count = 0
            for i in range(page_count):
                imgs = doc[i].get_images(full=True)
                for img_info in imgs:
                    img_count += 1
                    # img_info: (xref, smask, width, height, bpc, colorspace, alt_colorspace, name, filter, referencer)
                    w = img_info[2] if len(img_info) > 2 else 0
                    h = img_info[3] if len(img_info) > 3 else 0
                    if w > 0 and h > 0 and w * h < 10000:  # < 100x100 像素
                        small_img_count += 1
            if img_count > 0 and small_img_count > 0:
                issues.append(make_issue(
                    "DOC-211", SEV_INFO, None,
                    f"PDF 中 {small_img_count}/{img_count} 张图片分辨率过低（< 100x100 像素），打印可能模糊",
                    suggestion="替换为高分辨率图片（建议至少 300 DPI）",
                    basis="正式公告中的图片应确保打印清晰"))
        except Exception:
            pass

        # ---- DOC-212 文本层包含过多控制字符 ----
        issues.extend(_check_control_chars(full_text))

        return full_text, issues, meta
    finally:
        try:
            doc.close()
        except Exception:
            pass


PAGE_NO_RE = re.compile(r"(?:^|\s)(?:第\s*(\d{1,3})\s*页|-\s*(\d{1,3})\s*-|(\d{1,3})\s*/\s*\d{1,3})(?:\s|$)")


def _check_pdf_page_numbers(texts: list[str]) -> list[dict]:
    """DOC-208：页码缺失或不连续。"""
    if len(texts) < 3:
        return []          # 少于 3 页不做页码要求
    nums: list[int | None] = []
    for t in texts:
        tail = "\n".join(t.strip().splitlines()[-3:])   # 页码通常在页脚
        m = PAGE_NO_RE.search(tail)
        if m:
            val = next((g for g in m.groups() if g), None)
            nums.append(int(val) if val else None)
        else:
            nums.append(None)

    found = [n for n in nums if n is not None]
    if not found:
        return [make_issue(
            "DOC-208", SEV_INFO, None,
            f"共 {len(texts)} 页但未检测到页码",
            suggestion="为多页公告添加页脚页码",
            basis="多页正式文件宜标注页码")]
    if len(found) < len(texts) * 0.6:
        return [make_issue(
            "DOC-208", SEV_INFO, None,
            f"仅 {len(found)}/{len(texts)} 页检测到页码，可能存在缺页码",
            suggestion="检查页码是否覆盖全部页面",
            basis="页码应连续覆盖全文")]
    # 连续性
    breaks = [i for i in range(1, len(found)) if found[i] != found[i - 1] + 1]
    if breaks:
        return [make_issue(
            "DOC-208", SEV_INFO, None,
            f"页码序列不连续：{found[:12]}{'...' if len(found) > 12 else ''}",
            suggestion="检查是否漏页或页码设置错误",
            basis="页码应连续递增")]
    return []


# =========================================================================== #
# 共用
# =========================================================================== #

def _check_control_chars(text: str) -> list[dict]:
    """DOC-212：检测文本中的异常控制字符（编码损坏的残留）。"""
    issues: list[dict] = []
    # 检测 0x00-0x08, 0x0B-0x0C, 0x0E-0x1F 控制字符（除常见空白外）
    bad_ranges = [(0x00, 0x08), (0x0B, 0x0C), (0x0E, 0x1F)]
    found = []
    for i, ch in enumerate(text):
        cp = ord(ch)
        if any(lo <= cp <= hi for lo, hi in bad_ranges):
            found.append((i, ch, cp))
    if found:
        unique = set(cp for _, _, cp in found)
        detail = "、".join(f"U+{cp:04X}" for cp in sorted(unique)[:8])
        issues.append(make_issue(
            "DOC-212", SEV_ERROR, None,
            f"文本含 {len(found)} 个异常控制字符（{detail}），可能由编码损坏或二进制混入导致",
            suggestion="重新导出文档并确保文本编码正确",
            basis="公告文本中不应含不可见的控制字符"))
    return issues


def _mojibake_issues(text: str, rule_id: str) -> list[dict]:
    """把 text_quality.detect_mojibake 的结果转成审核问题（同类合并，最多 5 条）。"""
    issues: list[dict] = []
    hits = tq.detect_mojibake(text)
    if not hits:
        return issues
    by_kind: dict[str, list[dict]] = {}
    for h in hits:
        by_kind.setdefault(h["kind"], []).append(h)
    for kind, group in list(by_kind.items())[:5]:
        first = group[0]
        hint = f"；疑似正确文本『{first['repair_hint']}』" if first["repair_hint"] else ""
        issues.append(make_issue(
            rule_id, SEV_ERROR, first["line"],
            f"检测到乱码（{kind}，{len(group)} 处），首处片段：『{first['fragment']}』{hint}",
            suggestion=("参照建议文本人工核对并修正编码；本工具只提示不自动修改文件"
                        if first["repair_hint"] else
                        "检查文件编码与字体嵌入设置，重新生成文档"),
            basis="公告出现乱码将导致内容无法被正确阅读"))
    return issues


def load_preset(preset_id: str) -> dict | None:
    p = PRESETS_DIR / f"{preset_id}.json"
    if not p.exists():
        print(f"[audit-doc] ⚠ 预设不存在，跳过预设比对: {preset_id}", file=sys.stderr)
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"[audit-doc] ⚠ 预设解析失败，跳过预设比对: {exc}", file=sys.stderr)
        return None


def extract_text_and_issues(path, preset_id: str | None = None) -> tuple[str, list[dict], dict]:
    """供 audit_announcement.py 复用的统一入口。

    返回 (纯文本, 文档级问题列表, 元信息)。非 docx/pdf 返回 ("", [], {})。
    """
    p = Path(path)
    suffix = p.suffix.lower()
    preset = load_preset(preset_id) if preset_id else None
    if suffix == ".docx":
        return audit_docx(p, preset)
    if suffix == ".pdf":
        return audit_pdf(p)
    return "", [], {}


def render_report(target: dict, issues: list[dict], meta: dict) -> tuple[str, str, dict]:
    errors = [x for x in issues if x["severity"] == SEV_ERROR]
    warns = [x for x in issues if x["severity"] == SEV_WARN]
    infos = [x for x in issues if x["severity"] == SEV_INFO]

    out = ["=" * 60, "文档格式审核报告", "=" * 60, "", "一、审核对象",
           f"  文件: {target['file']}"]
    for k, v in meta.items():
        out.append(f"  {k}: {v}")
    out.append("")

    def section(idx, name, icon, items):
        out.append(f"{idx}、{name} {icon}（共 {len(items)} 项）")
        if not items:
            out.append("  无")
        for n, it in enumerate(items, 1):
            loc = f"第 {it['line']} 段/行" if it["line"] else "-"
            out.append(f"  {n}. [{it['rule_id']}] {it['message']}")
            out.append(f"     位置: {loc}")
            if it["suggestion"]:
                out.append(f"     建议: {it['suggestion']}")
            if it["basis"]:
                out.append(f"     依据: {it['basis']}")
        out.append("")

    section("二", "错误", "❌", errors)
    section("三", "警告", "⚠", warns)
    section("四", "建议", "💡", infos)

    verdict = "不通过" if errors else ("有条件通过" if warns else "通过")
    out.append("五、结论")
    out.append(f"  {verdict}")
    out.append(f"  统计: {len(errors)} 错误 / {len(warns)} 警告 / {len(infos)} 建议")
    return "\n".join(out), verdict, {"错误": len(errors), "警告": len(warns), "建议": len(infos)}


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description="Word/PDF 文档格式与乱码审核")
    parser.add_argument("--input", required=True, help="文档文件（.docx/.pdf）")
    parser.add_argument("--preset", help="风格预设 id，给出后比对正文字体字号")
    parser.add_argument("--output", help="审核报告 JSON 输出路径")
    args = parser.parse_args(argv)

    p = Path(args.input)
    if not p.exists():
        print(f"[audit-doc] ✗ 输入文件不存在: {args.input}", file=sys.stderr)
        return 2
    if p.suffix.lower() not in (".docx", ".pdf"):
        print(f"[audit-doc] ✗ 仅支持 .docx / .pdf，收到: {p.suffix}"
              f"（文本类公告请用 audit_announcement.py）", file=sys.stderr)
        return 2

    _text, issues, meta = extract_text_and_issues(p, args.preset)
    report_text, verdict, stats = render_report({"file": str(p)}, issues, meta)
    print(report_text)

    if args.output:
        payload = {
            "审核对象": {"文件": str(p), **meta},
            "问题": issues,
            "统计": stats,
            "结论": verdict,
        }
        Path(args.output).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[audit-doc] ✓ JSON 报告已写入: {args.output}")

    return 1 if stats["错误"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
