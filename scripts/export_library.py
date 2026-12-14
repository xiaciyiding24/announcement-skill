#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 模板库批量导出脚本。

按条件筛选模板，打包为 ZIP（含模板 JSON + Excel 索引表）。

用法:
  python export_library.py --output <output.zip>
  python export_library.py --output <output.zip> --institution listed-company
  python export_library.py --output <output.zip> --institution bank --preset listed-disclosure
  python export_library.py --output <output.xlsx> --excel-only
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR
DB_PATH = SKILL_DIR / "library" / "templates.db"
TEMPLATES_DIR = SKILL_DIR / "templates"
PRESETS_DIR = SKILL_DIR / "presets"


def _ensure_index() -> sqlite3.Connection | None:
    """索引缺失或为空时自动建库并扫描模板，省去导出前手动 init + scan。"""
    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH))
        try:
            count = conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0]
        except sqlite3.Error:
            count = 0
        if count:
            return conn
        conn.close()
    try:
        import manage_library as ml
        conn = ml.init_db()
        scanned = ml.scan_all_templates(conn)
        print(f"[export] 已自动建立索引：{scanned} 个模板")
        return conn
    except Exception as e:  # noqa: BLE001
        print(f"[export] ✗ 自动建立索引失败: {e}", file=sys.stderr)
        return None


def query_templates(conn: sqlite3.Connection, institution: str = "", ann_type: str = "", preset: str = "") -> list[dict]:
    """查询符合条件的模板。"""
    sql = "SELECT * FROM templates WHERE 1=1"
    params: list = []
    if institution:
        sql += " AND institution_type = ?"
        params.append(institution)
    if ann_type:
        sql += " AND announcement_type = ?"
        params.append(ann_type)
    if preset:
        sql += " AND style_preset = ?"
        params.append(preset)
    sql += " ORDER BY institution_type, announcement_type"
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql, params)]


def export_excel(rows: list[dict], output_path: str) -> bool:
    """导出 Excel 索引表。返回是否成功（openpyxl 缺失时由调用方报失败退出码）。"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("[export] ✗ openpyxl 未安装，请运行: pip install openpyxl", file=sys.stderr)
        return False

    wb = Workbook()
    ws = wb.active
    ws.title = "模板索引"

    # 表头
    headers = ["序号", "模板ID", "机构类型", "公告类型", "中文名", "英文名", "风格预设", "字段数", "监管依据", "来源", "文件路径", "创建时间"]
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    # 数据
    for i, r in enumerate(rows, 1):
        ws.cell(row=i + 1, column=1, value=i)
        ws.cell(row=i + 1, column=2, value=r["template_id"])
        ws.cell(row=i + 1, column=3, value=r["institution_type"])
        ws.cell(row=i + 1, column=4, value=r["announcement_type"])
        ws.cell(row=i + 1, column=5, value=r["name_cn"])
        ws.cell(row=i + 1, column=6, value=r["name_en"])
        ws.cell(row=i + 1, column=7, value=r["style_preset"])
        ws.cell(row=i + 1, column=8, value=r["field_count"])
        ws.cell(row=i + 1, column=9, value=r["regulation_basis"])
        ws.cell(row=i + 1, column=10, value=r["source"])
        ws.cell(row=i + 1, column=11, value=r["file_path"])
        ws.cell(row=i + 1, column=12, value=r["created_at"])

    # 列宽
    widths = [6, 40, 20, 25, 30, 30, 20, 8, 40, 10, 60, 20]
    for col, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = w

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print(f"[export] ✓ Excel 索引已生成: {output_path} ({len(rows)} 条)")
    return True


def export_zip(rows: list[dict], output_path: str, include_presets: bool = True, include_schema: bool = True) -> None:
    """打包 ZIP（含模板 JSON + 预设 + Schema + Excel 索引）。"""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        # 1. 模板 JSON 文件
        for r in rows:
            file_path = r["file_path"]
            if Path(file_path).exists():
                arcname = f"templates/{r['institution_type']}/{r['template_id']}.json"
                zf.write(file_path, arcname)

        # 2. 风格预设
        if include_presets:
            for preset_file in PRESETS_DIR.glob("*.json"):
                zf.write(str(preset_file), f"presets/{preset_file.name}")

        # 3. Schema
        if include_schema:
            schema_path = TEMPLATES_DIR / "_schema.json"
            if schema_path.exists():
                zf.write(str(schema_path), "templates/_schema.json")

        # 4. Excel 索引（生成到临时内存）
        try:
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "模板索引"
            headers = ["序号", "模板ID", "机构类型", "公告类型", "中文名", "风格预设", "字段数", "来源"]
            ws.append(headers)
            for i, r in enumerate(rows, 1):
                ws.append([i, r["template_id"], r["institution_type"], r["announcement_type"],
                          r["name_cn"], r["style_preset"], r["field_count"], r["source"]])
            import io
            buf = io.BytesIO()
            wb.save(buf)
            zf.writestr("模板索引.xlsx", buf.getvalue())
        except ImportError:
            # openpyxl 不可用时用 CSV
            import io, csv
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["序号", "模板ID", "机构类型", "公告类型", "中文名", "风格预设", "字段数", "来源"])
            for i, r in enumerate(rows, 1):
                writer.writerow([i, r["template_id"], r["institution_type"], r["announcement_type"],
                                r["name_cn"], r["style_preset"], r["field_count"], r["source"]])
            zf.writestr("模板索引.csv", buf.getvalue().encode("utf-8-sig"))

        # 5. README（说明文件）
        readme = f"""announcement-skill 模板库导出
======================
导出时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
模板数量: {len(rows)}
机构分布: {', '.join(set(r['institution_type'] for r in rows))}

目录结构:
  templates/<机构>/<模板ID>.json   模板文件
  presets/<预设名>.json            风格预设
  templates/_schema.json           模板 Schema
  模板索引.xlsx                     索引表

使用方式:
  将 templates/ 目录复制到 announcement-skill/templates/ 即可使用
"""
        zf.writestr("README.txt", readme.encode("utf-8"))

    size = Path(output_path).stat().st_size
    print(f"[export] ✓ ZIP 已生成: {output_path} ({size} bytes, {len(rows)} 个模板)")


def main() -> int:
    parser = argparse.ArgumentParser(description="模板库批量导出")
    parser.add_argument("--output", required=True, help="输出路径（.zip 或 .xlsx）")
    parser.add_argument("--institution", default="", help="机构类型筛选")
    parser.add_argument("--type", default="", help="公告类型筛选")
    parser.add_argument("--preset", default="", help="风格预设筛选")
    parser.add_argument("--excel-only", action="store_true", help="仅导出 Excel 索引（不打包 ZIP）")
    args = parser.parse_args()

    conn = _ensure_index()
    if conn is None:
        return 1
    rows = query_templates(conn, args.institution, args.type, args.preset)
    conn.close()

    if not rows:
        print("[export] ✗ 没有符合条件的模板", file=sys.stderr)
        return 1

    print(f"[export] 筛选到 {len(rows)} 个模板")

    if args.excel_only or args.output.endswith(".xlsx"):
        return 0 if export_excel(rows, args.output) else 1
    export_zip(rows, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - 进度打 stdout、失败打 stderr 并返回非零退出码；MCP 侧用 _silent() 捕获后看退出码。
# - 注释只保留非显然决策（为什么要自动建索引、为什么 Excel 失败要让调用方知道）。
