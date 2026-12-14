#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 模板库管理脚本。

提供模板库的 CRUD 与分类浏览，维护 SQLite 索引。

子命令:
  init    初始化 SQLite 数据库
  list    浏览/筛选模板
  add     添加模板到库（扫描 JSON 文件并建索引）
  add-record  解析结果入库（分支 C，读取解析结果 JSON）
  delete  删除模板（仅删索引，不删 JSON 文件，除非 --purge）
  stats   统计库状态

用法:
  python manage_library.py init
  python manage_library.py list --institution listed-company
  python manage_library.py list --type annual-report
  python manage_library.py add --file <template.json>
  python manage_library.py add-record --json <result.json>
  python manage_library.py scan  # 扫描所有模板 JSON 重建索引
  python manage_library.py delete --id <template_id>
  python manage_library.py stats
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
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


# ============================================================================
# 数据库初始化
# ============================================================================

def init_db() -> sqlite3.Connection:
    """初始化 SQLite 数据库，建表。"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    conn.executescript("""
    CREATE TABLE IF NOT EXISTS templates (
        template_id      TEXT PRIMARY KEY,
        institution_type TEXT NOT NULL,
        announcement_type TEXT NOT NULL,
        name_cn          TEXT,
        name_en          TEXT,
        style_preset     TEXT,
        regulation_basis TEXT,
        file_path        TEXT NOT NULL,
        source           TEXT DEFAULT 'manual',
        source_url       TEXT,
        field_count      INTEGER DEFAULT 0,
        created_at       TEXT,
        updated_at       TEXT,
        tags             TEXT
    );

    CREATE TABLE IF NOT EXISTS crawled_records (
        record_id    INTEGER PRIMARY KEY AUTOINCREMENT,
        url          TEXT,
        url_hash     TEXT UNIQUE,
        title        TEXT,
        publish_date TEXT,
        stock_code   TEXT,
        content_hash TEXT,
        file_path    TEXT,
        source       TEXT,
        crawl_time   TEXT,
        confidence   REAL DEFAULT 0,
        parsed_json  TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_templates_institution ON templates(institution_type);
    CREATE INDEX IF NOT EXISTS idx_templates_type ON templates(announcement_type);
    CREATE INDEX IF NOT EXISTS idx_templates_preset ON templates(style_preset);
    CREATE INDEX IF NOT EXISTS idx_crawled_url_hash ON crawled_records(url_hash);
    """)
    conn.commit()
    return conn


# ============================================================================
# 模板扫描与索引
# ============================================================================

def scan_all_templates(conn: sqlite3.Connection) -> int:
    """扫描 templates/ 下所有 JSON，重建索引。返回扫描数量。"""
    count = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # v1.7 扁平化：模板平铺在 templates/ 根目录（合同模板带 contracts- 文件名前缀），
    # 跳过 _ 开头的 Schema 文件；模板 JSON 缺 institution_type 时从文件名前缀推导。
    # 这里用 rglob 而不是 glob：v1.2 及更早版本把学习到的模板写进过 templates/<机构>/
    # 子目录，老用户的库里仍有这类文件，平铺扫描会让它们永远进不了索引。
    for json_file in sorted(TEMPLATES_DIR.rglob("*.json")):
        if json_file.name.startswith("_"):
            continue
        institution = ("contracts" if json_file.stem.startswith("contracts-")
                       else json_file.stem.split("-", 1)[0])
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
            template_id = data.get("template_id", json_file.stem)
            field_count = len(data.get("fields", []))
            conn.execute("""
                INSERT OR REPLACE INTO templates
                (template_id, institution_type, announcement_type, name_cn, name_en,
                 style_preset, regulation_basis, file_path, source, source_url,
                 field_count, created_at, updated_at, tags)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                template_id,
                data.get("institution_type", institution),
                data.get("announcement_type", ""),
                data.get("name_cn", ""),
                data.get("name_en", ""),
                data.get("style_preset", ""),
                data.get("regulation_basis", ""),
                str(json_file),
                data.get("metadata", {}).get("source", "manual"),
                data.get("metadata", {}).get("source_url", ""),
                field_count,
                data.get("metadata", {}).get("created_at", now),
                now,
                ",".join(data.get("metadata", {}).get("tags", [])),
            ))
            count += 1
        except Exception as e:
            print(f"[manage][scan] ✗ {json_file.name}: {e}", file=sys.stderr)
    conn.commit()
    return count


def add_template(conn: sqlite3.Connection, file_path: str) -> bool:
    """添加单个模板到库。"""
    p = Path(file_path)
    if not p.exists():
        print(f"[manage][add] ✗ 文件不存在: {file_path}", file=sys.stderr)
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        template_id = data.get("template_id", p.stem)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # v1.0.1 修复：检查是否已存在并提示用户（不再静默覆盖）
        existing = conn.execute(
            "SELECT template_id, updated_at FROM templates WHERE template_id=?",
            (template_id,),
        ).fetchone()
        if existing:
            print(f"[manage][add] ⚠ 模板已存在: {template_id} (上次更新: {existing['updated_at']})，将覆盖")

        conn.execute("""
            INSERT OR REPLACE INTO templates
            (template_id, institution_type, announcement_type, name_cn, name_en,
             style_preset, regulation_basis, file_path, source, field_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            template_id,
            data.get("institution_type", ""),
            data.get("announcement_type", ""),
            data.get("name_cn", ""),
            data.get("name_en", ""),
            data.get("style_preset", ""),
            data.get("regulation_basis", ""),
            str(p),
            data.get("metadata", {}).get("source", "uploaded"),
            len(data.get("fields", [])),
            now, now,
        ))
        conn.commit()
        print(f"[manage][add] ✓ 已添加/更新: {template_id}")
        return True
    except Exception as e:
        print(f"[manage][add] ✗ {e}", file=sys.stderr)
        return False


# ============================================================================
# 列表与筛选
# ============================================================================

def list_templates(conn: sqlite3.Connection, institution: str = "", ann_type: str = "", preset: str = "") -> list[dict]:
    """按条件筛选模板。"""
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
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def _normalize_parsed_result(data: dict) -> dict:
    """把分支 C 解析结果（兼容中文键）规范化为 add_crawled_record 所需字段。"""
    def pick(*keys, default=""):
        for k in keys:
            v = data.get(k)
            if v:
                return v
        return default
    normalized = {
        "url": pick("url", "关联URL", "原文URL", "链接"),
        "title": pick("title", "标题"),
        "publish_date": pick("publish_date", "发布日期", "日期"),
        "stock_code": pick("stock_code", "股票代码", "证券代码"),
        "content_markdown": pick("content_markdown", "原文markdown", "正文markdown", "正文", "markdown"),
        "source": pick("source", "来源", default="crawled"),
        "confidence": data.get("confidence", data.get("置信度", 0.0)),
        "file_path": pick("downloaded_pdf", "file_path", "下载文件", "文件路径"),
    }
    # 保留原始字段（含中文键），便于 parsed_json 追溯
    return {**data, **normalized}


def add_crawled_record(conn: sqlite3.Connection, record: dict) -> int:
    """添加爬取/上传的公告记录。返回 record_id。

    去重逻辑：INSERT 前先按 url_hash 或 content_hash 查重，命中则打印提示并更新
    已有记录，而非静默覆盖；url 为空时 url_hash 退化为 content_hash 充当主键，
    避免空串 url_hash 让所有无 URL 记录互相覆盖。
    """
    url = record.get("url", "")
    content_hash = hashlib.md5(record.get("content_markdown", "").encode()).hexdigest()
    # v1.0.2 修复：url 为空时 url_hash 用 content_hash 充当主键，避免空串互撞
    url_hash = hashlib.md5(url.encode()).hexdigest() if url else content_hash
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # v1.0.2 修复：INSERT 前按 url_hash 或 content_hash 查重
    existing = conn.execute(
        "SELECT record_id, title FROM crawled_records WHERE url_hash=? OR content_hash=?",
        (url_hash, content_hash),
    ).fetchone()

    values = (
        url, url_hash,
        record.get("title", ""),
        record.get("publish_date", ""),
        record.get("stock_code", ""),
        content_hash,
        record.get("downloaded_pdf", record.get("file_path", "")),
        record.get("source", "crawled"),
        record.get("crawl_time", now),
        record.get("confidence", 0.0),
        json.dumps(record, ensure_ascii=False),
    )

    if existing:
        print(f"[manage][add-record] ⚠ 记录已存在: record_id={existing['record_id']} "
              f"({existing['title']})，将更新而非重复插入")
        conn.execute("""
            UPDATE crawled_records SET url=?, url_hash=?, title=?, publish_date=?,
                stock_code=?, content_hash=?, file_path=?, source=?, crawl_time=?,
                confidence=?, parsed_json=?
            WHERE record_id=?
        """, values + (existing["record_id"],))
        conn.commit()
        return existing["record_id"]

    cur = conn.execute("""
        INSERT INTO crawled_records
        (url, url_hash, title, publish_date, stock_code, content_hash, file_path,
         source, crawl_time, confidence, parsed_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, values)
    conn.commit()
    return cur.lastrowid


# ============================================================================
# 统计
# ============================================================================

def stats(conn: sqlite3.Connection) -> dict:
    """返回库统计信息。"""
    template_count = conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0]
    crawled_count = conn.execute("SELECT COUNT(*) FROM crawled_records").fetchone()[0]
    by_institution = {r["institution_type"]: r["cnt"] for r in conn.execute(
        "SELECT institution_type, COUNT(*) as cnt FROM templates GROUP BY institution_type ORDER BY cnt DESC"
    )}
    by_preset = {r["style_preset"]: r["cnt"] for r in conn.execute(
        "SELECT style_preset, COUNT(*) as cnt FROM templates GROUP BY style_preset ORDER BY cnt DESC"
    )}
    return {
        "total_templates": template_count,
        "total_crawled_records": crawled_count,
        "by_institution": by_institution,
        "by_preset": by_preset,
        "db_path": str(DB_PATH),
    }


# ============================================================================
# 表格对齐辅助（中英文混排对齐，v1.0.1 修复中文列宽错位）
# ============================================================================

def _display_width(s) -> int:
    """计算字符串显示宽度（中文/全角=2，英文/数字=1）。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1 for c in str(s))


def _pad(s, width: int) -> str:
    """按显示宽度左对齐填充空格。"""
    return str(s) + ' ' * max(0, width - _display_width(s))


def _truncate(s, max_width: int) -> str:
    """按显示宽度截断字符串（超长加 …）。"""
    import unicodedata
    if _display_width(s) <= max_width:
        return s
    result, cur = '', 0
    for c in str(s):
        cw = 2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1
        if cur + cw > max_width - 1:
            return result + '…'
        result += c
        cur += cw
    return result


# ============================================================================
# 主入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="模板库管理")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="初始化 SQLite 数据库")
    sub.add_parser("scan", help="扫描所有模板 JSON 重建索引")
    sub.add_parser("stats", help="统计库状态")

    p_list = sub.add_parser("list", help="浏览/筛选模板")
    p_list.add_argument("--institution", default="", help="机构类型筛选")
    p_list.add_argument("--type", default="", help="公告类型筛选")
    p_list.add_argument("--preset", default="", help="风格预设筛选")
    p_list.add_argument("--json", action="store_true", help="输出 JSON 格式")

    p_add = sub.add_parser("add", help="添加模板到库")
    p_add.add_argument("--file", required=True, help="模板 JSON 文件路径")

    p_addrec = sub.add_parser("add-record", help="解析结果入库（分支 C，SQLite 去重）")
    p_addrec.add_argument("--json", required=True, dest="json_file", help="解析结果 JSON 文件路径")

    p_del = sub.add_parser("delete", help="删除模板")
    p_del.add_argument("--id", required=True, help="template_id")
    p_del.add_argument("--purge", action="store_true", help="同时删除 JSON 文件")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    conn = init_db()

    if args.command == "init":
        print(f"[manage] ✓ 数据库已初始化: {DB_PATH}")
        return 0

    if args.command == "scan":
        count = scan_all_templates(conn)
        print(f"[manage] ✓ 扫描完成，索引 {count} 个模板")
        return 0

    if args.command == "stats":
        s = stats(conn)
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 0

    if args.command == "list":
        rows = list_templates(conn, args.institution, args.type, args.preset)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            # v1.0.1 修复：使用 _pad/_truncate 按显示宽度对齐，中文不再错位
            headers = ["template_id", "机构", "类型", "预设", "字段数"]
            widths = [40, 20, 25, 22, 8]
            # 表头
            header_line = "  ".join(_pad(h, w) for h, w in zip(headers, widths))
            print(header_line)
            print("-" * _display_width(header_line))
            for r in rows:
                cells = [
                    _truncate(r["template_id"], widths[0]),
                    _truncate(r["institution_type"], widths[1]),
                    _truncate(r["announcement_type"], widths[2]),
                    _truncate(r["style_preset"] or "-", widths[3]),
                    str(r["field_count"]),
                ]
                print("  ".join(_pad(c, w) for c, w in zip(cells, widths)))
            print(f"\n共 {len(rows)} 个模板")
        return 0

    if args.command == "add":
        return 0 if add_template(conn, args.file) else 1

    if args.command == "add-record":
        p = Path(args.json_file)
        if not p.exists():
            print(f"[manage][add-record] ✗ 文件不存在: {args.json_file}", file=sys.stderr)
            return 1
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[manage][add-record] ✗ JSON 解析失败: {e}", file=sys.stderr)
            return 1
        record = _normalize_parsed_result(data)
        if not record.get("file_path"):
            record["file_path"] = str(p)
        rid = add_crawled_record(conn, record)
        print(f"[manage][add-record] ✓ 已入库: record_id={rid} 标题={record.get('title', '')}")
        return 0

    if args.command == "delete":
        row = conn.execute("SELECT file_path FROM templates WHERE template_id = ?", (args.id,)).fetchone()
        if not row:
            print(f"[manage][delete] ✗ 模板不存在: {args.id}", file=sys.stderr)
            return 1
        conn.execute("DELETE FROM templates WHERE template_id = ?", (args.id,))
        conn.commit()
        print(f"[manage][delete] ✓ 已删除索引: {args.id}")
        if args.purge and row["file_path"]:
            Path(row["file_path"]).unlink(missing_ok=True)
            print(f"[manage][delete] ✓ 已删除文件: {row['file_path']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
