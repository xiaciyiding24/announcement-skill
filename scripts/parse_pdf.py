#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PDF 解析脚本：提取文本/表格/元信息，扫描页自动 OCR，输出结构化 JSON。

使用系统 Python 3.11 运行（路径见 setup.sh 检测结果或环境变量 ANNOUNCEMENT_SYS_PY311；依赖 fitz / pdfplumber / paddleocr）：
  python scripts/parse_pdf.py \\
      --input <file.pdf> --output <result.json> [--ocr-lang ch] [--dpi 300]

解析策略：
  1. 文本层优先：page.get_text("text")，某页文本 < 50 字符判定为扫描页
  2. 扫描页 OCR：page.get_pixmap(dpi) 渲染 PNG -> PaddleOCR 识别
  3. 表格抽取：pdfplumber page.extract_tables()
  4. 元信息：doc.metadata + 正则提取公告编号/证券代码/日期
  5. OCR 结果按 bbox y0 升序、x0 升序拼回阅读顺序，conf<0.6 丢弃
  6. PaddleOCR 首次导入慢，失败时回退到仅 fitz 文本层
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR

# 扫描页判定阈值（字符数）
SCAN_TEXT_THRESHOLD = 50
# 大文件分批阈值（页数）
LARGE_FILE_THRESHOLD = 50
BATCH_SIZE = 20
# OCR 置信度门槛
OCR_CONF_THRESHOLD = 0.6

# 元信息正则
STOCK_CODE_RE = re.compile(r"证券代码[:：\s]*([0-9]{6})")
ANNOUNCE_NO_RE = re.compile(r"公告编号[:：\s]*([A-Za-z0-9\-:]+)")
DATE_RE = re.compile(r"(19|20)\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}日?")


# --------------------------------------------------------------------------- #
# PaddleOCR 封装
# --------------------------------------------------------------------------- #
def init_ocr(lang: str):
    """初始化 PaddleOCR 引擎，失败返回 None。"""
    try:
        from paddleocr import PaddleOCR  # noqa: WPS433 (延迟导入)
    except Exception as exc:  # pragma: no cover - 依赖环境
        print(f"[WARN] PaddleOCR 导入失败，扫描页将无法 OCR: {exc}", file=sys.stderr)
        return None
    try:
        return PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)
    except TypeError:
        # 新版 PaddleOCR 可能不支持 show_log 参数
        try:
            return PaddleOCR(use_angle_cls=True, lang=lang)
        except Exception as exc:
            print(f"[WARN] PaddleOCR 初始化失败: {exc}", file=sys.stderr)
            return None
    except Exception as exc:
        print(f"[WARN] PaddleOCR 初始化失败: {exc}", file=sys.stderr)
        return None


def _sort_ocr_lines(ocr_lines):
    """按 bbox y0 升序、x0 升序排序（行内按 x，跨行按 y 分桶）。"""
    parsed = []
    for line in ocr_lines or []:
        try:
            bbox, (text, conf) = line
            # bbox: [[x1,y1],[x2,y2],[x3,y3],[x4,y4]]
            y0 = bbox[0][1]
            x0 = bbox[0][0]
            parsed.append((y0, x0, text, conf))
        except (ValueError, TypeError):
            continue
    # 行分桶：y0 相近（<15px）视为同一行
    parsed.sort(key=lambda t: t[1])  # 先按 x 排
    parsed.sort(key=lambda t: round(t[0] / 15))  # 再按行桶排（稳定排序保留行内 x 序）
    return parsed


def ocr_image_file(ocr_engine, img_path, conf_threshold=OCR_CONF_THRESHOLD):
    """对单张图片做 OCR，返回 (markdown_text, items, avg_conf)。"""
    if ocr_engine is None:
        return "", [], 0.0
    try:
        result = ocr_engine.ocr(str(img_path), cls=True)
    except Exception as exc:
        print(f"[WARN] OCR 失败 {img_path}: {exc}", file=sys.stderr)
        return "", [], 0.0
    if not result or result[0] is None:
        return "", [], 0.0
    items = _sort_ocr_lines(result[0])
    kept = [it for it in items if it[3] >= conf_threshold]
    if not kept:
        kept = items  # 全部低置信度时也保留，避免空结果
    # 同行文本用空格连接，不同行用换行
    lines = []
    current_bucket = None
    current_parts = []
    for y0, x0, text, conf in kept:
        bucket = round(y0 / 15)
        if current_bucket is None or bucket != current_bucket:
            if current_parts:
                lines.append(" ".join(current_parts))
            current_bucket = bucket
            current_parts = [text]
        else:
            current_parts.append(text)
    if current_parts:
        lines.append(" ".join(current_parts))
    markdown = "\n".join(lines)
    confs = [it[3] for it in kept]
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return markdown, kept, avg_conf


# --------------------------------------------------------------------------- #
# PDF 解析
# --------------------------------------------------------------------------- #
def render_page_png(doc, page_idx, dpi, tmp_dir) -> Path:
    """渲染指定页为 PNG，返回图片路径。"""
    page = doc[page_idx]
    pix = page.get_pixmap(dpi=dpi)
    img_path = tmp_dir / f"page_{page_idx + 1:04d}.png"
    pix.save(str(img_path))
    return img_path


def parse_page_text(doc, page_idx) -> str:
    """提取页面文本层。"""
    page = doc[page_idx]
    return page.get_text("text") or ""


def extract_tables(pdfplumber_pages, page_idx):
    """用 pdfplumber 抽取指定页的表格。"""
    tables = []
    try:
        page = pdfplumber_pages[page_idx]
        raw_tables = page.extract_tables() or []
        for tbl_idx, tbl in enumerate(raw_tables):
            rows = []
            for row in tbl:
                cleaned = [(cell or "").strip() for cell in row]
                rows.append(cleaned)
            tables.append({
                "page": page_idx + 1,
                "table_index": tbl_idx + 1,
                "rows": rows,
                "row_count": len(rows),
                "col_count": max((len(r) for r in rows), default=0),
            })
    except Exception as exc:
        print(f"[WARN] 表格抽取失败 page={page_idx + 1}: {exc}", file=sys.stderr)
    return tables


def extract_metadata(doc, full_text):
    """从 doc.metadata 与全文中提取元信息。"""
    meta = dict(doc.metadata or {}) if doc is not None else {}
    announcement_no = None
    stock_code = None
    dates = []
    if full_text:
        m = STOCK_CODE_RE.search(full_text)
        if m:
            stock_code = m.group(1)
        m = ANNOUNCE_NO_RE.search(full_text)
        if m:
            announcement_no = m.group(1)
        for m in DATE_RE.finditer(full_text):
            dates.append(m.group(0))
        dates = list(dict.fromkeys(dates))  # 去重保序
    return {
        "title": meta.get("title", ""),
        "author": meta.get("author", ""),
        "subject": meta.get("subject", ""),
        "creator": meta.get("creator", ""),
        "producer": meta.get("producer", ""),
        "creationDate": meta.get("creationDate", ""),
        "modDate": meta.get("modDate", ""),
        "announcement_no": announcement_no,
        "stock_code": stock_code,
        "dates": dates,
    }


def parse_pdf(input_path: str, ocr_lang: str, dpi: int) -> dict:
    """主解析流程；无论成功或抛错，都释放 PDF 句柄并清掉临时图目录。

    Windows 上未 close 的 fitz 文档会一直锁住源文件，mkdtemp 里的 300dpi PNG
    也会留在临时目录不清；两者都只在中途异常时泄漏，正常路径看不出来。
    """
    cleanup: list = []
    try:
        return _parse_pdf(input_path, ocr_lang, dpi, cleanup)
    finally:
        for fn in cleanup:
            try:
                fn()
            except Exception:  # noqa: BLE001 - 清理失败不应盖掉真正的解析异常
                pass


def _parse_pdf(input_path: str, ocr_lang: str, dpi: int, cleanup: list) -> dict:
    input_file = Path(input_path)
    if not input_file.exists():
        raise FileNotFoundError(f"输入文件不存在: {input_file}")

    import fitz  # PyMuPDF
    import pdfplumber

    doc = fitz.open(str(input_file))
    cleanup.append(doc.close)
    # 临时图目录在打开文档之后立刻登记清理，后续任何一步抛错都不留残目录
    tmp_dir = Path(tempfile.mkdtemp(prefix="parse_pdf_"))
    cleanup.append(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
    page_count = len(doc)
    print(f"[INFO] 打开 PDF: {input_file.name}, 共 {page_count} 页", file=sys.stderr)

    # 初始化 OCR 引擎
    ocr_engine = init_ocr(ocr_lang)
    if ocr_engine is None:
        print("[WARN] OCR 引擎不可用，所有页面仅使用文本层", file=sys.stderr)

    tmp_images = []

    pages_text = []  # 每页 markdown
    page_methods = []  # 每页解析方式 text/ocr
    page_confs = []  # 每页置信度
    all_tables = []

    # pdfplumber 打开一次复用
    with pdfplumber.open(str(input_file)) as plumber_doc:
        plumber_pages = plumber_doc.pages

        is_large = page_count > LARGE_FILE_THRESHOLD
        batches = range(0, page_count, BATCH_SIZE) if is_large else [0]

        for batch_start in batches:
            if is_large:
                batch_end = min(batch_start + BATCH_SIZE, page_count)
                print(f"[INFO] 处理批次 {batch_start + 1}-{batch_end}/{page_count}", file=sys.stderr)
                page_range = range(batch_start, batch_end)
            else:
                page_range = range(page_count)

            for page_idx in page_range:
                text = parse_page_text(doc, page_idx)
                # 表格（无论文本/OCR 页都尝试抽表）
                all_tables.extend(extract_tables(plumber_pages, page_idx))

                if len(text.strip()) >= SCAN_TEXT_THRESHOLD:
                    pages_text.append(text.strip())
                    page_methods.append("text")
                    page_confs.append(1.0)
                else:
                    # 扫描页 -> OCR
                    if ocr_engine is None:
                        pages_text.append(text.strip() if text.strip() else "")
                        page_methods.append("text")
                        page_confs.append(0.0 if not text.strip() else 1.0)
                        continue
                    img_path = render_page_png(doc, page_idx, dpi, tmp_dir)
                    tmp_images.append(str(img_path))
                    md, _items, avg_conf = ocr_image_file(ocr_engine, img_path)
                    pages_text.append(md)
                    page_methods.append("ocr")
                    page_confs.append(float(avg_conf))

    # 汇总
    full_markdown = "\n\n".join(
        f"<!-- page {i + 1} -->\n{txt}" for i, txt in enumerate(pages_text) if txt
    )

    # 解析方式
    ocr_count = sum(1 for m in page_methods if m == "ocr")
    if ocr_count == 0:
        parse_method = "text"
    elif ocr_count == len(page_methods):
        parse_method = "ocr"
    else:
        parse_method = "mixed"

    # 平均置信度
    valid_confs = [c for c in page_confs if c > 0]
    avg_confidence = sum(valid_confs) / len(valid_confs) if valid_confs else 0.0

    # 元信息（在 doc 关闭前提取；关闭由 parse_pdf 的 finally 统一负责）
    meta = extract_metadata(doc, full_markdown)

    # OCR 临时图目录同样交给 finally 清理（300dpi PNG 占用大，避免磁盘泄漏）

    # 统一 schema 顶层字段（SKILL.md 声明），原有键全部保留
    title = meta.get("title", "").strip()
    if not title:
        # 从正文第一行非空文本推断标题
        for line in full_markdown.split("\n"):
            line = line.strip().lstrip("#").strip()
            if line and not line.startswith("<!--"):
                title = line
                break
    if not title:
        title = input_file.stem
    publish_date = meta.get("dates", [""])[0] if meta.get("dates") else ""

    result = {
        # SKILL.md 统一 schema 顶层字段
        "标题": title,
        "证券代码": meta.get("stock_code") or "",
        "发布日期": publish_date,
        "来源": str(input_file.resolve()),
        "原文markdown": full_markdown,
        "关联URL": "",
        # 原有字段（向后兼容）
        "文件名": input_file.name,
        "文件路径": str(input_file.resolve()),
        "页数": page_count,
        "解析方式": parse_method,
        "正文markdown": full_markdown,
        "表格": all_tables,
        "元信息": meta,
        "置信度": round(avg_confidence, 4),
        "临时图路径": tmp_images,
        "临时图目录": "已清理",
        "ocr引擎": "paddleocr" if ocr_engine is not None else "none",
        "ocr语言": ocr_lang,
        "渲染dpi": dpi,
        "扫描页数": ocr_count,
        "文本页数": len(page_methods) - ocr_count,
    }
    return result


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PDF 解析：文本/表格/元信息提取，扫描页自动 OCR",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", default="", help="输入 PDF 文件路径")
    parser.add_argument("--output", default="", help="输出 JSON 文件路径")
    parser.add_argument("--ocr-lang", default="ch", help="PaddleOCR 语言（ch/en/...），默认 ch")
    parser.add_argument("--dpi", type=int, default=300, help="扫描页渲染 DPI，默认 300")
    return parser


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.input:
        parser.error("缺少 --input 参数")
    if not args.output:
        parser.error("缺少 --output 参数")

    try:
        result = parse_pdf(args.input, args.ocr_lang, args.dpi)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"[ERROR] PDF 解析失败: {exc}", file=sys.stderr)
        return 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"[OK] 解析完成: {result['页数']} 页, 方式={result['解析方式']}, "
          f"置信度={result['置信度']}, 表格={len(result['表格'])} 个", file=sys.stderr)
    print(f"[OK] 结果已写入: {output_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
