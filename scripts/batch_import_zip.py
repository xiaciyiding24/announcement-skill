#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill ZIP 批量导入脚本。

功能：ZIP 批量上传 -> 解压（修中文乱码/防 zip slip）-> 按类型解析
（pdf/图片/docx/txt/md/html）-> 自动分类 -> SQLite 入库（去重）-> 生成模板候选。

子命令:
  import    导入 ZIP 文件

用法:
  python batch_import_zip.py import --zip <路径> [--institution <机构名>] \\
      [--max N] [--learn-templates] [--output <报告.json>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from batch_crawl_institution import (
    classify_announcement,
    get_category_name,
    _build_template_from_item,
    _infer_institution_type,
    save_json,
)
from manage_library import init_db, add_crawled_record, _normalize_parsed_result
from crawl_announcement import extract_content

from _paths import SKILL_DIR, resolve_sys_py311, safe_name
SCRIPTS_DIR = SKILL_DIR / "scripts"
CRAWLED_DIR = SKILL_DIR / "library" / "crawled"
# 系统 Python 3.11（带 fitz/paddleocr），用于 subprocess 解析 PDF/图片
SYS_PY311 = resolve_sys_py311()

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"}
TEXT_EXTS = {".txt", ".md"}
HTML_EXTS = {".htm", ".html"}


# ============================================================================
# 阶段 1: 解压 ZIP
# ============================================================================

def fix_zip_name(name: str) -> str:
    """修复 Windows 中文 zip 乱码：zipfile 对非 UTF-8 flag 的文件名按 cp437
    解码，需 cp437->gbk 重解码；失败则保留原名。"""
    try:
        return name.encode("cp437").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def extract_zip(zip_path: Path, batch_dir: Path) -> list[Path]:
    """解压 zip 到 batch_dir。跳过 __MACOSX/、. 开头项、目录项；防 zip slip。
    返回解压出的文件路径列表。"""
    batch_dir.mkdir(parents=True, exist_ok=True)
    batch_root = batch_dir.resolve()
    extracted: list[Path] = []

    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = fix_zip_name(info.filename)
            parts = Path(name).parts
            # 跳过 __MACOSX/、__pycache__/ 与 . 开头的目录/文件
            if any(p in ("__MACOSX", "__pycache__") or p.startswith(".") for p in parts):
                continue
            target = (batch_dir / name).resolve()
            # 防 zip slip：解压目标必须在批次目录内
            if batch_root != target and batch_root not in target.parents:
                print(f"[zipimport] ⚠ 跳过可疑路径（zip slip）: {name}", file=sys.stderr)
                continue
            # Windows 保留名/非法字符：CON.txt 会"解压成功"，之后读它拿到的是控制台设备字节
            safe_parts = tuple(safe_name(p, fallback="_") for p in parts)
            if safe_parts != parts:
                renamed = str(Path(*safe_parts))
                print(f"[zipimport] ⚠ 修正不安全路径: {name} -> {renamed}", file=sys.stderr)
                target = (batch_dir / Path(*safe_parts)).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                dst.write(src.read())
            extracted.append(target)
    return extracted


# ============================================================================
# 阶段 2: 类型探测与解析（统一 schema）
# ============================================================================

def _make_result(file_path: Path, title: str, markdown: str, method: str,
                 confidence: float, tables: list | None = None,
                 publish_date: str = "", stock_code: str = "") -> dict:
    """组装统一解析 schema（v1.0.2）。"""
    return {
        "标题": title,
        "证券代码": stock_code,
        "发布日期": publish_date,
        "来源": "zip-import",
        "原文markdown": markdown,
        "关联URL": "",
        "解析方式": method,
        "表格": tables or [],
        "置信度": confidence,
        "正文markdown": markdown,
        "文件名": file_path.name,
        "元信息": {"file_path": str(file_path), "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
    }


def _run_subprocess_parser(script: str, file_path: Path) -> dict:
    """调系统 Python 3.11 跑 parse_pdf.py / ocr_image.py，读回结果 JSON。"""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        tmp_out = Path(tf.name)
    try:
        proc = subprocess.run(
            [SYS_PY311, str(SCRIPTS_DIR / script),
             "--input", str(file_path), "--output", str(tmp_out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=600,
        )
        if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size == 0:
            hint = ""
            if SYS_PY311 == sys.executable:
                hint = "（SYS_PY311 回退到默认 python，可能缺 fitz/paddleocr；请设置环境变量 ANNOUNCEMENT_SYS_PY311 指向带这些库的 Python 3.11）"
            raise RuntimeError(f"{script} 失败(rc={proc.returncode}){hint}: {(proc.stderr or '')[-300:]}")
        return json.loads(tmp_out.read_text(encoding="utf-8"))
    finally:
        tmp_out.unlink(missing_ok=True)


def parse_pdf_file(file_path: Path) -> dict:
    """PDF -> subprocess parse_pdf.py（输出已是统一 schema）。"""
    result = _run_subprocess_parser("parse_pdf.py", file_path)
    result.setdefault("文件名", file_path.name)
    result.setdefault("来源", "zip-import")
    return result


def parse_image_file(file_path: Path) -> dict:
    """图片 -> subprocess ocr_image.py，包装为统一 schema。"""
    raw = _run_subprocess_parser("ocr_image.py", file_path)
    markdown = raw.get("正文markdown", "")
    title = next((ln.strip() for ln in markdown.splitlines() if ln.strip()), file_path.stem)
    return _make_result(file_path, title, markdown,
                        f"ocr-{raw.get('识别方式', 'paddleocr')}",
                        float(raw.get("置信度", 0.0)))


def parse_docx_file(file_path: Path) -> dict:
    """DOCX -> 默认 python 内联 python-docx 抽取段落与表格。"""
    import docx  # python-docx

    doc = docx.Document(str(file_path))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    title = paragraphs[0] if paragraphs else file_path.stem

    lines = list(paragraphs)
    tables: list[dict] = []
    for i, table in enumerate(doc.tables):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        tables.append({"index": i, "columns": rows[0], "rows": rows[1:]})
        # 表格转 markdown 行
        lines.append("| " + " | ".join(rows[0]) + " |")
        lines.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
        for r in rows[1:]:
            lines.append("| " + " | ".join(r) + " |")

    return _make_result(file_path, title, "\n\n".join(lines),
                        "python-docx", 0.95, tables)


def _read_text_with_fallback(file_path: Path) -> str:
    raw = file_path.read_bytes()
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_text_file(file_path: Path) -> dict:
    """TXT/MD -> 直接读取。"""
    text = _read_text_with_fallback(file_path)
    title = next((ln.strip().lstrip("# ").strip() for ln in text.splitlines() if ln.strip()),
                 file_path.stem)
    return _make_result(file_path, title, text, "text", 1.0)


def parse_html_file(file_path: Path) -> dict:
    """HTM/HTML -> crawl_announcement.extract_content()。"""
    from bs4 import BeautifulSoup

    html = _read_text_with_fallback(file_path)
    soup = BeautifulSoup(html, "lxml")
    content, tables = extract_content(soup)
    title_el = soup.select_one("h1") or soup.select_one("title")
    title = title_el.get_text(strip=True) if title_el else file_path.stem
    return _make_result(file_path, title, content, "html-extract", 0.9, tables)


def parse_one_file(file_path: Path) -> dict:
    """按扩展名分发解析。不支持的类型抛 ValueError。"""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return parse_pdf_file(file_path)
    if ext in IMAGE_EXTS:
        return parse_image_file(file_path)
    if ext == ".docx":
        return parse_docx_file(file_path)
    if ext in TEXT_EXTS:
        return parse_text_file(file_path)
    if ext in HTML_EXTS:
        return parse_html_file(file_path)
    raise ValueError(f"不支持的文件类型: {ext or '(无扩展名)'}（二进制文件不支持上传）")


# ============================================================================
# 阶段 4: 入库（去重判定）
# ============================================================================

def _find_existing_record(conn, record: dict) -> int | None:
    """按 add_crawled_record 的去重逻辑预判是否已存在，返回 record_id。"""
    url = record.get("url", "")
    content_hash = hashlib.md5(record.get("content_markdown", "").encode()).hexdigest()
    url_hash = hashlib.md5(url.encode()).hexdigest() if url else content_hash
    row = conn.execute(
        "SELECT record_id FROM crawled_records WHERE url_hash=? OR content_hash=?",
        (url_hash, content_hash),
    ).fetchone()
    return row["record_id"] if row else None


# ============================================================================
# 阶段 5: 模板候选
# ============================================================================

def generate_template_candidates(parsed_items: list[dict], institution: str,
                                 batch_dir: Path) -> list[Path]:
    """按分类分组，每组取置信度最高（并列取正文最长）的样本生成模板候选。
    返回生成的模板文件路径列表。"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for it in parsed_items:
        groups[it["_category"]].append(it)

    templates_dir = batch_dir / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    for category, items in sorted(groups.items()):
        best = max(items, key=lambda x: (float(x.get("置信度", 0.0)),
                                         len(x.get("原文markdown", ""))))
        item = {
            "title": best.get("标题", ""),
            "content_text": best.get("原文markdown", ""),
            "date": best.get("发布日期", ""),
            "url": best.get("关联URL", ""),
        }
        template = _build_template_from_item(item, category, institution)
        out = templates_dir / f"{category}.json"
        save_json(out, template)
        paths.append(out)
        print(f"  ✓ {get_category_name(category)}: 模板候选已生成（{len(template.get('fields', []))} 字段）")
    return paths


# ============================================================================
# 主流程
# ============================================================================

def cmd_import(args) -> int:
    zip_path = Path(args.zip)
    if not zip_path.exists():
        print(f"[zipimport] ✗ ZIP 不存在: {zip_path}", file=sys.stderr)
        return 1

    batch_dir = CRAWLED_DIR / f"{safe_name(zip_path.stem, fallback='batch')}-{datetime.now().strftime('%Y%m%d')}"
    institution = args.institution or ""

    print("=" * 60)
    print(f"  ZIP 批量导入")
    print("=" * 60)

    # ---- 1. 解压 ----
    print(f"\n1. 解压 ZIP")
    print(f"   zip 文件: {zip_path}")
    files = extract_zip(zip_path, batch_dir)
    if args.max:
        files = files[: args.max]
    print(f"   批次目录: {batch_dir}")
    print(f"   解压文件: {len(files)} 个")

    # ---- 2. 解析 ----
    print(f"\n2. 类型探测与解析")
    parsed_items: list[dict] = []   # 成功项（带 _category/_inst_type/_file）
    failed: list[dict] = []         # {文件名, 原因}
    skipped: list[dict] = []        # {文件名, 原因}
    for f in files:
        try:
            result = parse_one_file(f)
        except ValueError as e:
            skipped.append({"文件名": f.name, "原因": str(e)})
            print(f"   ⊘ {f.name}: {e}")
            continue
        except Exception as e:
            failed.append({"文件名": f.name, "原因": str(e)})
            print(f"   ✗ {f.name}: {e}")
            continue
        result["_file"] = f.name
        parsed_items.append(result)
        print(f"   ✓ {f.name}（{result.get('解析方式', '')}）")

    # ---- 3. 分类 ----
    print(f"\n3. 自动分类")
    for it in parsed_items:
        title = it.get("标题", "")
        content = it.get("原文markdown", "")
        it["_category"] = classify_announcement(title, content[:2000])
        # 机构类型：--institution 指定时优先，否则按内容推断
        it["_inst_type"] = institution or _infer_institution_type(title, content)
        print(f"   {it['_file']} -> {get_category_name(it['_category'])}")

    # ---- 4. 入库 ----
    print(f"\n4. 入库（SQLite 去重）")
    conn = init_db()
    new_ids: list[int] = []
    dup_ids: list[int] = []
    classification_records: list[dict] = []
    for it in parsed_items:
        record = _normalize_parsed_result(it)
        record["file_path"] = it.get("元信息", {}).get("file_path", "")
        existing_id = _find_existing_record(conn, record)
        rid = add_crawled_record(conn, record)
        status = "去重跳过" if existing_id is not None else "新增"
        (dup_ids if existing_id is not None else new_ids).append(rid)
        classification_records.append({
            "文件名": it["_file"],
            "标题": it.get("标题", ""),
            "分类": it["_category"],
            "分类名": get_category_name(it["_category"]),
            "机构类型": it["_inst_type"],
            "record_id": rid,
            "状态": status,
        })
    save_json(batch_dir / "_classification.json", {
        "zip": str(zip_path),
        "batch_dir": str(batch_dir),
        "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "items": classification_records,
        "failed": failed,
        "skipped": skipped,
    })

    # ---- 5. 模板候选 ----
    template_paths: list[Path] = []
    if args.learn_templates and parsed_items:
        print(f"\n5. 生成模板候选")
        inst_for_template = institution or (parsed_items[0]["_inst_type"] if parsed_items else "unknown")
        template_paths = generate_template_candidates(parsed_items, inst_for_template, batch_dir)

    # ---- 汇总报告 ----
    cat_counter = Counter(it["_category"] for it in parsed_items)
    report = {
        "zip": str(zip_path),
        "batch_dir": str(batch_dir),
        "total_files": len(files),
        "parsed_ok": len(parsed_items),
        "failed": failed,
        "skipped": skipped,
        "category_distribution": {get_category_name(c): n for c, n in cat_counter.most_common()},
        "db_new_count": len(new_ids),
        "db_new_record_ids": new_ids,
        "db_dup_count": len(dup_ids),
        "db_dup_record_ids": dup_ids,
        "template_candidates": [str(p) for p in template_paths],
    }

    print("\n" + "=" * 60)
    print(f"  导入完成报告")
    print("=" * 60)
    print(f"1) zip 文件: {zip_path}")
    print(f"2) 批次目录: {batch_dir}")
    print(f"3) 文件总数: {len(files)} / 解析成功: {len(parsed_items)} / "
          f"失败: {len(failed)} / 跳过: {len(skipped)}")
    for x in failed:
        print(f"     ✗ {x['文件名']}: {x['原因']}")
    for x in skipped:
        print(f"     ⊘ {x['文件名']}: {x['原因']}")
    print(f"4) 分类分布:")
    for name, n in report["category_distribution"].items():
        print(f"     {name}: {n} 条")
    print(f"5) 入库: 新增 {len(new_ids)} 条（record_id: {new_ids}）/ "
          f"去重跳过 {len(dup_ids)} 条（record_id: {dup_ids}）")
    print(f"6) 模板候选: {len(template_paths)} 个")
    if template_paths:
        print(f"   模板目录: {batch_dir / 'templates'}")
        print(f"   确认后用 python manage_library.py add --file <模板.json> 导入主模板库")

    if args.output:
        save_json(Path(args.output), report)
        print(f"\n报告已写入: {args.output}")
    return 0  # 失败数>0 不影响成功项入库，仍返回 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ZIP 批量导入（解压+解析+分类+入库+模板候选）")
    sub = parser.add_subparsers(dest="command")

    p_import = sub.add_parser("import", help="导入 ZIP 文件")
    p_import.add_argument("--zip", required=True, help="ZIP 文件路径")
    p_import.add_argument("--institution", default="", help="机构名称（可选，未指定自动推断）")
    p_import.add_argument("--max", type=int, default=0, help="最多处理的文件数（0=不限）")
    p_import.add_argument("--learn-templates", action="store_true", help="按分类生成模板候选")
    p_import.add_argument("--output", default="", help="报告 JSON 输出路径")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1
    if args.command == "import":
        return cmd_import(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
