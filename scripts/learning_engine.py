#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 自主学习进化引擎。

4 大功能：
  1. log         记录使用习惯（模板/字段/字体/修改）
  2. analyze     分析使用日志，生成偏好画像
  3. learn-template  从解析后的公告提取模板结构建议
  4. suggest     生成模板优化建议 + 个性化风格预设

数据存储:
  library/learning_log.json      使用日志
  library/user_preferences.json  偏好画像
  library/template_suggestions.json  模板建议
  library/user_presets/          个性化预设

用法:
  python learning_engine.py log --template <id> --fields <fields.json> --preset <preset> [--modified <modifications.json>]
  python learning_engine.py analyze
  python learning_engine.py learn-template --parsed <parsed.json> [--institution <type>]
  python learning_engine.py suggest
  python learning_engine.py suggestions [--type optimization|template|preset]
  python learning_engine.py apply --id <suggestion_id>
"""
from __future__ import annotations

import argparse
import hashlib
import uuid
import json
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR
DB_PATH = SKILL_DIR / "library" / "templates.db"
LOG_PATH = SKILL_DIR / "library" / "learning_log.json"
PREFS_PATH = SKILL_DIR / "library" / "user_preferences.json"
SUGGESTIONS_PATH = SKILL_DIR / "library" / "template_suggestions.json"
USER_PRESETS_DIR = SKILL_DIR / "library" / "user_presets"
TEMPLATES_DIR = SKILL_DIR / "templates"
PRESETS_DIR = SKILL_DIR / "presets"


def _ensure_dirs():
    for p in [LOG_PATH.parent, USER_PRESETS_DIR]:
        p.mkdir(parents=True, exist_ok=True)


def _load_json(path: Path, default=None) -> Any:
    """读状态文件；损坏时备份原件再回退默认值。

    半截 JSON（旧版非原子写留下的）会让每一条学习命令都抛异常，
    整个学习闭环就此卡死；这里把它降级成"当前无数据"并留一份可恢复的备份。
    """
    if not path.exists():
        return default if default is not None else {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        backup = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}")
        try:
            path.replace(backup)
            print(f"[learn] ✗ {path.name} 无法解析（{e}），已备份为 {backup.name}",
                  file=sys.stderr)
        except OSError:
            print(f"[learn] ✗ {path.name} 无法解析且备份失败: {e}", file=sys.stderr)
        return default if default is not None else {}


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件再原子替换：中断不会留下半截 JSON 毁掉日志/建议库
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


@contextmanager
def _file_lock(path: Path, timeout: float = 10.0, stale: float = 60.0):
    """对"读-改-写"的 JSON 状态文件加跨进程互斥锁。

    MCP server 与 CLI 可能同时写 learning_log.json / template_suggestions.json，
    两边各自读全量再写回时后写的会整份覆盖前写的（不是丢一条，是丢一批）。
    用 O_EXCL 创建锁文件，两个平台语义一致，无需额外依赖。
    拿不到锁时降级为不加锁执行：宁可偶发丢一条记录，也不要阻塞生成主流程。
    """
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + timeout
    acquired = False
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            acquired = True
            break
        except FileExistsError:
            try:
                if time.monotonic() - lock.stat().st_mtime > stale:
                    lock.unlink()      # 持锁进程崩溃留下的死锁，超时后抢占
                    continue
            except OSError:
                break
            if time.monotonic() >= deadline:
                print(f"[learn] ⚠ 获取锁超时（{lock.name}），本次写入未加互斥",
                      file=sys.stderr)
                break
            time.sleep(0.05)
        except OSError:
            break
    try:
        yield
    finally:
        if acquired:
            try:
                lock.unlink()
            except OSError:
                pass


# ============================================================================
# 功能 1: 使用习惯记录
# ============================================================================

def cmd_log(args) -> int:
    """记录一次使用。"""
    _ensure_dirs()
    try:
        fields = json.loads(Path(args.fields).read_text(encoding="utf-8")) if args.fields else {}
        font_overrides = (json.loads(Path(args.font_overrides).read_text(encoding="utf-8"))
                          if args.font_overrides else {})
        modified = json.loads(Path(args.modified).read_text(encoding="utf-8")) if args.modified else []
    except (OSError, json.JSONDecodeError) as e:
        print(f"[learn][log] ✗ 参数文件读取失败: {e}", file=sys.stderr)
        return 1
    if not isinstance(fields, dict) or not isinstance(font_overrides, dict) or not isinstance(modified, list):
        print("[learn][log] ✗ fields/font_overrides 须为对象、modified 须为数组", file=sys.stderr)
        return 1

    entry = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "template_id": args.template,
        "preset": args.preset,
        "fields": fields,
        "font_overrides": font_overrides,
        "modified": modified,
        "action": args.action or "generate",
    }
    with _file_lock(LOG_PATH):
        log = _load_json(LOG_PATH, [])
        if not isinstance(log, list):
            log = []
        log.append(entry)
        _save_json(LOG_PATH, log)
        total = len(log)
    print(f"[learn][log] ✓ 已记录使用: {entry['id']} (模板={args.template}, 预设={args.preset})")
    print(f"[learn][log] 日志总数: {total}")
    return 0


# ============================================================================
# 功能 2: 偏好画像分析
# ============================================================================

def cmd_analyze(args) -> int:
    """分析使用日志，生成偏好画像。"""
    _ensure_dirs()
    log = _load_json(LOG_PATH, [])
    if not log:
        print("[learn][analyze] 无使用日志，请先生成公告", file=sys.stderr)
        return 1

    # 统计模板使用频率
    template_freq = Counter(e["template_id"] for e in log if e.get("template_id"))
    preset_freq = Counter(e["preset"] for e in log if e.get("preset"))

    # 统计字段默认值（出现 >=2 次的值才记录）
    field_values: dict[str, Counter] = defaultdict(Counter)
    for e in log:
        for k, v in e.get("fields", {}).items():
            if isinstance(v, (str, int, float, bool)):
                field_values[k][str(v)] += 1

    field_defaults = {}
    for k, counter in field_values.items():
        top = counter.most_common(1)[0]
        if top[1] >= 2:  # 至少出现 2 次
            field_defaults[k] = {"value": top[0], "count": top[1]}

    # 统计字体覆盖偏好
    font_overrides: dict[str, Counter] = defaultdict(Counter)
    for e in log:
        for k, v in e.get("font_overrides", {}).items():
            if isinstance(v, dict):
                font_overrides[k][json.dumps(v, ensure_ascii=False)] += 1

    font_prefs = {}
    for k, counter in font_overrides.items():
        top = counter.most_common(1)[0]
        if top[1] >= 2:
            font_prefs[k] = {"config": json.loads(top[0]), "count": top[1]}

    # 统计修改频率（哪些字段经常被改）
    modification_freq = Counter()
    for e in log:
        for mod in e.get("modified", []):
            if isinstance(mod, dict):
                modification_freq[mod.get("field", mod.get("key", "unknown"))] += 1
            elif isinstance(mod, str):
                modification_freq[mod] += 1

    prefs = {
        "analyzed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_uses": len(log),
        "template_frequency": [{"template_id": t, "count": c} for t, c in template_freq.most_common()],
        "preset_frequency": [{"preset": p, "count": c} for p, c in preset_freq.most_common()],
        "field_defaults": field_defaults,
        "font_overrides": font_prefs,
        "frequent_modifications": [{"field": f, "count": c} for f, c in modification_freq.most_common(10)],
        "most_used_template": template_freq.most_common(1)[0][0] if template_freq else None,
        "most_used_preset": preset_freq.most_common(1)[0][0] if preset_freq else None,
    }
    _save_json(PREFS_PATH, prefs)
    print(f"[learn][analyze] ✓ 偏好画像已生成: {PREFS_PATH}")
    print(f"  总使用次数: {prefs['total_uses']}")
    print(f"  最常用模板: {prefs['most_used_template']}")
    print(f"  最常用预设: {prefs['most_used_preset']}")
    print(f"  字段默认值: {len(field_defaults)} 个")
    print(f"  字体偏好: {len(font_prefs)} 项")
    print(f"  频繁修改字段: {len(prefs['frequent_modifications'])} 个")
    return 0


# ============================================================================
# 功能 3: 从上传公告学习新模板
# ============================================================================

def cmd_learn_template(args, return_suggestion: bool = False):
    """从解析后的公告提取模板结构建议。

    return_suggestion=True 时直接回传建议字典（MCP 工具用），CLI 调用仍返回退出码。
    """
    _ensure_dirs()
    parsed = json.loads(Path(args.parsed).read_text(encoding="utf-8"))

    # 提取结构（同时兼容 crawl 输出的英文键和 parse_pdf/ocr_image 输出的中文键）
    meta = parsed.get("元信息", {})
    if not isinstance(meta, dict):
        meta = {}
    title = parsed.get("title") or parsed.get("标题") or meta.get("title", "")
    content = (parsed.get("content_markdown")
               or parsed.get("原文markdown")
               or parsed.get("正文markdown", ""))
    tables = parsed.get("tables") or parsed.get("表格") or []
    stock_code = parsed.get("stock_code") or parsed.get("证券代码") or meta.get("stock_code", "")
    meta_dates = meta.get("dates") or []
    publish_date = (parsed.get("publish_date") or parsed.get("发布日期")
                    or (meta_dates[0] if meta_dates else ""))

    # 从 Markdown 提取章节结构
    sections = []
    current_section = None
    for line in content.split("\n"):
        line = line.strip()
        if line.startswith("# "):
            if current_section:
                sections.append(current_section)
            current_section = {"heading": line[2:], "level": "H1", "body": ""}
        elif line.startswith("## "):
            if current_section:
                sections.append(current_section)
            current_section = {"heading": line[3:], "level": "H2", "body": ""}
        elif line.startswith("### "):
            if current_section:
                sections.append(current_section)
            current_section = {"heading": line[4:], "level": "H3", "body": ""}
        elif current_section and line:
            # v1.1.5 修复：原拼接逻辑首行不带换行符，第二行直接粘连到第一行末尾，
            # 导致章节 body 丢行。现行与行之间补换行符。
            if current_section["body"]:
                current_section["body"] += "\n" + line
            else:
                current_section["body"] = line
    if current_section:
        sections.append(current_section)

    # 从表格提取字段（兼容 columns/header 结构和 rows 结构，rows 第一行当表头）
    table_fields = []
    for t in tables[:3]:  # 最多取 3 个表格
        cols = t.get("columns", t.get("header"))
        if cols is None:
            rows = t.get("rows") or []
            cols = rows[0] if rows else []
        for col in cols:
            col_str = str(col).strip()
            if not col_str:
                continue
            table_fields.append({"key": col_str.lower().replace(" ", "_"),
                                 "label": col_str, "type": "string", "required": False})

    # 推断机构类型
    institution = args.institution or _infer_institution(title, content, stock_code)

    # 生成模板候选：对标题+全文取哈希。
    # 旧实现只取 content[:500]，两篇标题相同、开头相同但后文不同的公告会算出同一个
    # template_id，入库时互相覆盖；全文哈希 + 12 位十六进制消除该碰撞。
    hash_title = title or parsed.get("文件名") or "未命名"
    digest = hashlib.sha256(f"{hash_title}\n{content}".encode("utf-8")).hexdigest()[:12]
    template_id = f"learned-{digest}"
    suggestion = {
        "suggestion_id": f"tpl-{uuid.uuid4().hex[:10]}",
        "type": "template",
        "status": "pending",  # pending / applied / rejected
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "learned_from_upload",
        "source_title": title,
        "source_url": parsed.get("url", ""),
        "proposed_template": {
            "template_id": template_id,
            "institution_type": institution,
            "announcement_type": "learned",
            "name_cn": title[:50] if title else "学习到的模板",
            "style_preset": _recommend_preset(institution),
            "fields": table_fields[:20],  # 最多 20 个字段
            "structure": {
                "title": {"text": title, "level": "H1"},
                "sections": sections[:10],  # 最多 10 个章节
            },
        },
        "confidence": 0.6 if sections and table_fields else 0.3,
    }

    with _file_lock(SUGGESTIONS_PATH):
        suggestions = _load_json(SUGGESTIONS_PATH, [])
        if not isinstance(suggestions, list):
            suggestions = []
        dup = next((s for s in suggestions
                    if s.get("type") == "template"
                    and (s.get("proposed_template") or {}).get("template_id") == template_id),
                   None)
        if dup is not None:
            # 同一份公告重复上传时不再堆建议：template_id 由全文哈希得出，相同即同文
            print(f"[learn][learn-template] ⚠ 已有相同模板建议 {dup['suggestion_id']}"
                  f"（状态={dup.get('status', 'pending')}），本次未重复记录")
            if return_suggestion:
                return {"ok": True, "duplicate": True, "suggestion": dup}
            return 0
        suggestions.append(suggestion)
        _save_json(SUGGESTIONS_PATH, suggestions)

    print(f"[learn][learn-template] ✓ 模板建议已生成: {suggestion['suggestion_id']}")
    print(f"  来源: {title[:50]}")
    print(f"  推断机构: {institution}")
    print(f"  提取章节: {len(sections)} 个")
    print(f"  提取字段: {len(table_fields)} 个")
    print(f"  置信度: {suggestion['confidence']}")
    print(f"  状态: pending（需确认后入库）")
    if return_suggestion:
        return {"ok": True, "duplicate": False, "suggestion": suggestion}
    return 0


def _infer_institution(title: str, content: str, stock_code: str) -> str:
    """从标题和内容推断机构类型。"""
    text = (title + " " + content).lower()
    if stock_code or "股份有限公司" in title or "上市" in text:
        return "listed-company"
    if "银行" in text:
        return "bank"
    if "基金" in text:
        return "fund-public"
    if "证券" in text or "券商" in text:
        return "securities"
    if "城投" in text or "融资平台" in text:
        return "city-investment"
    if "政府" in text or "人民政府" in text or "委员会" in title:
        return "government"
    if "大学" in text or "学院" in text:
        return "university"
    if "法院" in text or "破产" in text:
        return "judicial"
    if "招标" in text or "中标" in text:
        return "bidding"
    if "国企" in text or "集团" in title:
        return "soe"
    return "private"


def _recommend_preset(institution: str) -> str:
    """根据机构类型推荐预设。"""
    gov_types = {"government", "soe", "judicial", "institution"}
    commercial_types = {"private", "foreign", "internet", "university", "association", "professional"}
    if institution in gov_types:
        return "government-redhead"
    if institution in commercial_types:
        return "commercial-clean"
    return "listed-disclosure"


# ============================================================================
# 功能 4: 模板优化建议 + 个性化预设
# ============================================================================

def cmd_suggest(args) -> int:
    """生成模板优化建议和个性化风格预设。"""
    _ensure_dirs()
    prefs = _load_json(PREFS_PATH, {})
    if not prefs:
        print("[learn][suggest] 无偏好画像，请先运行 analyze", file=sys.stderr)
        return 1

    suggestions = _load_json(SUGGESTIONS_PATH, [])
    new_count = 0

    # 4a. 模板优化建议（频繁修改的字段）
    for mod in prefs.get("frequent_modifications", []):
        if mod["count"] >= 3:  # 修改 >=3 次才建议
            field_name = mod["field"]
            opt_hash = uuid.uuid4().hex[:10]
            suggestion = {
                "suggestion_id": f"opt-{opt_hash}",
                "type": "optimization",
                "status": "pending",
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "field": mod["field"],
                "modification_count": mod["count"],
                "description": f"字段 '{mod['field']}' 被用户修改 {mod['count']} 次，建议检查模板默认值或字段定义",
                "action": "review_field",
            }
            # 避免重复
            if not any(s.get("field") == mod["field"] and s.get("type") == "optimization" for s in suggestions):
                suggestions.append(suggestion)
                new_count += 1

    # 4b. 个性化风格预设
    font_overrides = prefs.get("font_overrides", {})
    if len(font_overrides) >= 2:  # 至少 2 项字体覆盖才生成预设
        preset_id = "user-personalized"
        user_fonts = {}
        for elem, info in font_overrides.items():
            user_fonts[elem] = info["config"]

        # 加载最常用预设作为基础
        base_preset_id = prefs.get("most_used_preset", "listed-disclosure")
        base_preset = _load_json(PRESETS_DIR / f"{base_preset_id}.json", {})

        # 合并用户偏好
        merged_fonts = {**base_preset.get("fonts", {}), **user_fonts}
        personalized = {
            "preset_id": preset_id,
            "name_cn": "个性化风格预设（自动学习）",
            "name_en": "User Personalized Preset (Auto-learned)",
            "description": f"基于 {prefs['total_uses']} 次使用记录自动生成的个性化预设，基础={base_preset_id}",
            "fonts": merged_fonts,
            "page": base_preset.get("page", {}),
            "learned_from": {
                "total_uses": prefs["total_uses"],
                "base_preset": base_preset_id,
                "override_count": len(font_overrides),
            },
        }
        preset_path = USER_PRESETS_DIR / f"{preset_id}.json"
        _save_json(preset_path, personalized)

        suggestion = {
            "suggestion_id": f"pre-{uuid.uuid4().hex[:10]}",
            "type": "preset",
            "status": "applied",  # 预设已自动生成
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "preset_id": preset_id,
            "preset_path": str(preset_path),
            "description": f"个性化预设已生成，基于 {len(font_overrides)} 项字体偏好覆盖",
            "base_preset": base_preset_id,
        }
        suggestions.append(suggestion)
        new_count += 1
        print(f"[learn][suggest] ✓ 个性化预设已生成: {preset_path}")

    _save_json(SUGGESTIONS_PATH, suggestions)
    print(f"[learn][suggest] ✓ 新增 {new_count} 条建议（共 {len(suggestions)} 条）")
    return 0


# ============================================================================
# 建议查看与应用
# ============================================================================

def cmd_suggestions(args) -> int:
    """查看所有建议。"""
    suggestions = _load_json(SUGGESTIONS_PATH, [])
    if args.type:
        suggestions = [s for s in suggestions if s.get("type") == args.type]
    if args.status:
        suggestions = [s for s in suggestions if s.get("status") == args.status]

    if not suggestions:
        print("[learn][suggestions] 无建议")
        return 0

    print(f"共 {len(suggestions)} 条建议:")
    for s in suggestions:
        status_icon = {"pending": "⏳", "applied": "✓", "rejected": "✗"}.get(s.get("status", "pending"), "?")
        print(f"  {status_icon} [{s['suggestion_id']}] {s['type']}: {s.get('description', s.get('source_title', ''))[:60]}")
    return 0


def cmd_apply(args) -> int:
    """应用某条建议。"""
    suggestions = _load_json(SUGGESTIONS_PATH, [])
    if not isinstance(suggestions, list):
        suggestions = []
    target = None
    for s in suggestions:
        if isinstance(s, dict) and s.get("suggestion_id") == args.id:
            target = s
            break
    if not target:
        print(f"[learn][apply] ✗ 建议不存在: {args.id}", file=sys.stderr)
        return 1

    if target.get("type") == "template":
        # 应用模板建议：写入 templates 目录
        template = target.get("proposed_template") or {}
        tid = template.get("template_id", "")
        if not tid:
            print("[learn][apply] ✗ 建议缺少 template_id，无法入库", file=sys.stderr)
            return 1
        inst = template.get("institution_type", "unknown")
        # v1.7 起 templates/ 全部平铺（scan_all_templates 只扫根目录），
        # 旧版写进 templates/<机构>/ 子目录，学习到的模板因此永远进不了库和索引。
        # 机构信息由 JSON 里的 institution_type 承载，文件名不再编码。
        file_path = TEMPLATES_DIR / f"{tid}.json"
        if file_path.exists():
            try:
                existing = json.loads(file_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing = {}
            if existing and not str(existing.get("template_id", "")).startswith("learned-"):
                print(f"[learn][apply] ✗ 目标文件已存在且非学习模板，拒绝覆盖: {file_path.name}",
                      file=sys.stderr)
                return 1
        _save_json(file_path, template)
        print(f"[learn][apply] ✓ 模板已入库: {file_path}")

        # 更新 SQLite 索引
        if DB_PATH.exists():
            conn = sqlite3.connect(str(DB_PATH))
            try:
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute("""
                    INSERT OR REPLACE INTO templates
                    (template_id, institution_type, announcement_type, name_cn, style_preset,
                     file_path, source, field_count, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'learned', ?, ?, ?)
                """, (
                    tid, inst, template.get("announcement_type", "learned"),
                    template.get("name_cn", ""), template.get("style_preset", ""),
                    str(file_path), len(template.get("fields", [])), now, now,
                ))
                conn.commit()
                print(f"[learn][apply] ✓ SQLite 索引已更新")
            except sqlite3.Error as e:
                print(f"[learn][apply] ⚠ SQLite 索引更新失败（模板文件已写入）: {e}",
                      file=sys.stderr)
            finally:
                conn.close()

    elif target["type"] == "optimization":
        print(f"[learn][apply] ⚠ 优化建议需手动处理: {target.get('description')}")
        print(f"  建议检查字段: {target.get('field')}")

    target["status"] = "applied"
    target["applied_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_json(SUGGESTIONS_PATH, suggestions)
    return 0


# ============================================================================
# 主入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="公告 skill 学习进化引擎")
    sub = parser.add_subparsers(dest="command")

    p_log = sub.add_parser("log", help="记录使用习惯")
    p_log.add_argument("--template", required=True, help="模板 ID")
    p_log.add_argument("--preset", default="listed-disclosure", help="使用的预设")
    p_log.add_argument("--fields", default="", help="字段值 JSON 文件路径")
    p_log.add_argument("--font-overrides", default="", help="字体覆盖 JSON 文件路径")
    p_log.add_argument("--modified", default="", help="修改记录 JSON 文件路径")
    p_log.add_argument("--action", default="generate", help="动作: generate/preview/export")

    sub.add_parser("analyze", help="分析使用日志，生成偏好画像")

    p_learn = sub.add_parser("learn-template", help="从解析后的公告学习新模板")
    p_learn.add_argument("--parsed", required=True, help="解析结果 JSON 文件路径")
    p_learn.add_argument("--institution", default="", help="机构类型（不传则自动推断）")

    sub.add_parser("suggest", help="生成模板优化建议和个性化预设")

    p_sug = sub.add_parser("suggestions", help="查看所有建议")
    p_sug.add_argument("--type", choices=["optimization", "template", "preset"], default="")
    p_sug.add_argument("--status", choices=["pending", "applied", "rejected"], default="")

    p_apply = sub.add_parser("apply", help="应用某条建议")
    p_apply.add_argument("--id", required=True, help="建议 ID")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1

    handlers = {
        "log": cmd_log,
        "analyze": cmd_analyze,
        "learn-template": cmd_learn_template,
        "suggest": cmd_suggest,
        "suggestions": cmd_suggestions,
        "apply": cmd_apply,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - CLI 用 print 汇报，库函数本身不打印；MCP 复用 cmd_* 时用 return_suggestion
#   直接回传结构，避免反向解析人类可读输出。
# - 注释保留历史 bug 的约束背景（哈希碰撞、子目录失效），这些读代码看不出来。
