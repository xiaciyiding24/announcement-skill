#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增强模板自维护工具。

让用户可以自己维护公告模板：增、删、查、改、导入、导出、验证、备份。
配合 local_llm.py 可从公告文本中自动提取模板结构。

用法：
    python manage_templates.py list [--institution <类型>] [--type <公告类型>]
    python manage_templates.py show --id <template_id>
    python manage_templates.py validate [--id <id>] [--all]
    python manage_templates.py export --id <id> --output <path.json>
    python manage_templates.py import --file <file.json> [--institution <类型>]
    python manage_templates.py backup --output <dir>
    python manage_templates.py stats
    python manage_templates.py extract --input <公告.md> [--llm]   # 从公告提取模板
    python manage_templates.py edit --id <id> --field <key> --set <value>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR, safe_name  # noqa: E402

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    _s = sys.stdout
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError, OSError):
        pass

TEMPLATES_DIR = SKILL_DIR / "templates"
SCHEMA_PATH = TEMPLATES_DIR / "_schema.json"
CONTRACT_SCHEMA_PATH = TEMPLATES_DIR / "_contracts-schema.json"
BACKUP_DIR = SKILL_DIR / "library" / "template_backups"


def _load_schema(contract: bool = False) -> dict | None:
    path = CONTRACT_SCHEMA_PATH if contract else SCHEMA_PATH
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def _is_contract(path: Path, data: dict | None = None) -> bool:
    """合同模板与公告模板的结构字段不同，校验要选对应 Schema。"""
    if path.name.startswith("contracts-"):
        return True
    return isinstance(data, dict) and bool(data.get("contract_type"))


def _find_template(template_id: str) -> Path | None:
    """查找模板文件（按文件名或 template_id）。"""
    # 直查文件名
    for p in TEMPLATES_DIR.rglob(f"{template_id}.json"):
        if not p.name.startswith("_"):
            return p
    # 扫描内容
    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("template_id") == template_id:
                return p
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return None


# ============================================================================
# 子命令
# ============================================================================

def cmd_list(args) -> int:
    """列出模板。"""
    templates: list[dict] = []
    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        inst = d.get("institution_type", "")
        atype = d.get("announcement_type", "")
        if args.institution and args.institution not in inst:
            continue
        if args.type and args.type not in atype:
            continue
        templates.append({
            "id": d.get("template_id", p.stem),
            "name": d.get("name_cn", d.get("name", "")),
            "institution": inst,
            "type": atype,
            "path": str(p),
            "fields": len(d.get("fields", [])),
            # 章节在 structure.sections 下，读顶层 sections 时所有模板恒显示 0
            "sections": len((d.get("structure") or {}).get("sections", [])),
        })

    if not templates:
        print("（无匹配模板）")
        return 0

    print(f"模板列表（共 {len(templates)} 个）")
    print("-" * 64)
    for t in templates:
        print(f"[{t['id']}] {t['name']}")
        print(f"    机构: {t['institution']}  |  类型: {t['type']}  |  "
              f"字段: {t['fields']}  |  章节: {t['sections']}")
        print(f"    路径: {t['path']}")
        print()
    return 0


def cmd_show(args) -> int:
    """显示模板详情。"""
    p = _find_template(args.id)
    if p is None:
        print(f"✗ 模板未找到: {args.id}")
        return 1
    d = json.loads(p.read_text(encoding="utf-8"))
    print(json.dumps(d, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args) -> int:
    """验证模板结构（公告模板与合同模板各用对应 Schema）。"""
    ann_schema = _load_schema(False)
    contract_schema = _load_schema(True)
    if ann_schema is None and contract_schema is None:
        print("⚠ 未找到 Schema 文件，跳过验证")
        return 0

    targets: list[Path] = []
    if args.id:
        p = _find_template(args.id)
        if p is None:
            print(f"✗ 模板未找到: {args.id}")
            return 1
        targets = [p]
    else:
        targets = sorted(TEMPLATES_DIR.rglob("*.json"))
        targets = [p for p in targets if not p.name.startswith("_")]

    ok = fail = 0
    for p in targets:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            print(f"✗ {p.name}: JSON 解析失败 - {e}")
            fail += 1
            continue
        if not isinstance(d, dict):
            print(f"✗ {p.name}: 顶层不是 object")
            fail += 1
            continue
        schema = contract_schema if _is_contract(p, d) else ann_schema
        if schema is None:
            print(f"⚠ {p.name}: 缺少对应 Schema，跳过")
            ok += 1
            continue
        errs = _validate_template(d, schema)
        if errs:
            print(f"✗ {p.name} ({d.get('template_id', '?')}):")
            for e in errs:
                print(f"     - {e}")
            fail += 1
        else:
            print(f"✓ {p.name}")
            ok += 1

    print(f"\n结果: {ok} 通过, {fail} 失败")
    return 1 if fail else 0


def _validate_template(tpl: dict, schema: dict) -> list[str]:
    """简单模板校验。"""
    errs = []
    if not tpl.get("template_id"):
        errs.append("缺少 template_id")
    if not tpl.get("name_cn") and not tpl.get("name"):
        errs.append("缺少 name_cn 或 name")
    required_props = schema.get("required", [])
    for prop in required_props:
        if prop not in tpl:
            errs.append(f"缺少必需属性: {prop}")
    if isinstance(tpl.get("structure"), dict):
        if not isinstance(tpl["structure"].get("sections", []), list):
            errs.append("structure.sections 必须是数组")
    if "sections" in tpl and not isinstance(tpl["sections"], list):
        errs.append("顶层 sections 无效，章节应放在 structure.sections 下")
    if tpl.get("contract_type"):
        clauses = tpl.get("clauses")
        if not isinstance(clauses, dict):
            errs.append("clauses 必须是对象")
        elif "signatures" not in clauses:
            errs.append("clauses 缺少 signatures（签署条款）")
    if "fields" in tpl:
        if not isinstance(tpl["fields"], list):
            errs.append("fields 必须是数组")
        else:
            for i, f in enumerate(tpl["fields"]):
                if isinstance(f, dict) and not f.get("key"):
                    errs.append(f"fields[{i}] 缺少 key")
    return errs


def cmd_export(args) -> int:
    """导出模板。"""
    p = _find_template(args.id)
    if p is None:
        print(f"✗ 模板未找到: {args.id}")
        return 1
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, out)
    print(f"✓ 已导出: {out}")
    return 0


def cmd_import(args) -> int:
    """导入模板。"""
    src = Path(args.file)
    if not src.exists():
        print(f"✗ 文件不存在: {args.file}")
        return 1
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"✗ JSON 解析失败: {e}")
        return 1
    if not isinstance(d, dict):
        print("✗ 顶层必须是 object")
        return 1

    tid = d.get("template_id", src.stem)
    # template_id 直接用作文件名：未过滤时 `..`/`:`/CON 会写到模板库外或让写入崩
    tid = safe_name(tid, fallback=src.stem)
    d["template_id"] = tid
    if args.institution:
        # 旧实现算了 inst 却没用：--institution 对导入结果毫无影响，
        # cmd_list 的机构过滤依赖 institution_type，因此这里落库。
        d["institution_type"] = args.institution
    schema = _load_schema(_is_contract(src, d))
    errs = _validate_template(d, schema or {}) if schema else []
    if errs:
        print(f"⚠ 模板有 {len(errs)} 个校验问题:")
        for e in errs:
            print(f"   - {e}")
        print("仍将导入（可能不完整）")

    dest = TEMPLATES_DIR / f"{tid}.json"

    if dest.exists():
        print(f"⚠ 已存在，将覆盖: {dest}")

    dest.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ 已导入: {dest}")
    return 0


def cmd_backup(args) -> int:
    """备份所有模板。"""
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"templates_backup_{ts}"
    backup_path = out_dir / backup_name

    # 将整个 templates 目录打包
    shutil.make_archive(str(backup_path), "zip", str(TEMPLATES_DIR))
    print(f"✓ 已备份到: {backup_path}.zip")

    # 同时生成清单
    manifest: list[dict] = []
    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            manifest.append({
                "template_id": d.get("template_id", p.stem),
                "name": d.get("name_cn", ""),
                "institution": d.get("institution_type", ""),
                "type": d.get("announcement_type", ""),
                "path": str(p.relative_to(TEMPLATES_DIR)),
            })
        except (json.JSONDecodeError, UnicodeDecodeError):
            manifest.append({"template_id": p.stem, "error": "parse failed",
                             "path": str(p.relative_to(TEMPLATES_DIR))})

    manifest_path = out_dir / f"manifest_{ts}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    print(f"✓ 清单: {manifest_path}")
    return 0


def cmd_stats(args) -> int:
    """统计模板库。"""
    total = 0
    by_institution: dict[str, int] = {}
    by_type: dict[str, int] = {}

    for p in sorted(TEMPLATES_DIR.rglob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        total += 1
        inst = d.get("institution_type", "unknown")
        atype = d.get("announcement_type", "unknown")
        by_institution[inst] = by_institution.get(inst, 0) + 1
        by_type[atype] = by_type.get(atype, 0) + 1

    print(f"模板总数: {total}")
    print(f"\n按机构类型:")
    for k in sorted(by_institution, key=by_institution.get, reverse=True):
        print(f"  {k}: {by_institution[k]}")
    print(f"\n按公告类型:")
    for k in sorted(by_type, key=by_type.get, reverse=True)[:15]:
        print(f"  {k}: {by_type[k]}")
    return 0


def cmd_extract(args) -> int:
    """从公告文本提取模板结构。"""
    inp = Path(args.input)
    if not inp.exists():
        print(f"✗ 文件不存在: {args.input}")
        return 1
    text = inp.read_text(encoding="utf-8")

    if args.llm:
        try:
            from local_llm import LocalLLM
            llm = LocalLLM()
            if not llm.available:
                print("⚠ 本地大模型不可用，使用基础提取")
            else:
                result = llm.suggest_template(text)
                if result:
                    print(result)
                    return 0
                print("⚠ 本地大模型未返回结果，使用基础提取")
        except ImportError:
            print("⚠ local_llm 模块不可用，使用基础提取")

    # 基础提取（无 LLM）：识别 markdown 标题 + 常见字段
    lines = text.splitlines()
    headings = []
    for line in lines:
        s = line.strip()
        if s.startswith("#"):
            headings.append(s)
        elif s and (s[0] in "一二三四五六七八九十" or s[:2] in ["（一", "(一"]):
            headings.append(s)

    import re
    fields = set()
    date_patterns = [
        r'\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日',
    ]
    for ptn in date_patterns:
        if re.search(ptn, text):
            fields.add("日期")

    amount_patterns = [r'\d[\d,]*\s*万元', r'\d[\d,]*\s*亿元']
    for ptn in amount_patterns:
        if re.search(ptn, text):
            fields.add("金额")

    result = {
        "提取方式": "基础提取（无 LLM）" if not args.llm else "本地大模型 + 基础提取",
        "章节标题": headings,
        "检测到的字段类型": sorted(fields),
        "建议模板ID": inp.stem,
        "原文前500字": text[:500],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_edit(args) -> int:
    """编辑模板字段。"""
    p = _find_template(args.id)
    if p is None:
        print(f"✗ 模板未找到: {args.id}")
        return 1
    d = json.loads(p.read_text(encoding="utf-8"))

    # 支持点号分隔的嵌套路径 (如 "fonts.body.font.cn")
    keys = args.field.split(".")
    target = d
    for k in keys[:-1]:
        if k not in target:
            target[k] = {}
        target = target[k]

    # 尝试类型推断
    raw_value = args.set
    try:
        value = json.loads(raw_value)
    except (json.JSONDecodeError, ValueError):
        value = raw_value

    target[keys[-1]] = value
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ 已更新: {args.id} -> {args.field} = {json.dumps(value, ensure_ascii=False)}")
    return 0


# ============================================================================
# 入口
# ============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="公告模板自维护工具")
    sub = parser.add_subparsers(dest="command")

    p_list = sub.add_parser("list")
    p_list.add_argument("--institution")
    p_list.add_argument("--type")

    p_show = sub.add_parser("show")
    p_show.add_argument("--id", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--id")
    p_val.add_argument("--all", action="store_true")

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--id", required=True)
    p_exp.add_argument("--output", required=True)

    p_imp = sub.add_parser("import")
    p_imp.add_argument("--file", required=True)
    p_imp.add_argument("--institution")

    p_bak = sub.add_parser("backup")
    p_bak.add_argument("--output", required=True)

    sub.add_parser("stats")

    p_ext = sub.add_parser("extract")
    p_ext.add_argument("--input", required=True)
    p_ext.add_argument("--llm", action="store_true")

    p_ed = sub.add_parser("edit")
    p_ed.add_argument("--id", required=True)
    p_ed.add_argument("--field", required=True)
    p_ed.add_argument("--set", required=True)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    cmds = {
        "list": cmd_list, "show": cmd_show, "validate": cmd_validate,
        "export": cmd_export, "import": cmd_import, "backup": cmd_backup,
        "stats": cmd_stats, "extract": cmd_extract, "edit": cmd_edit,
    }
    return cmds[args.command](args)


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - CLI 命令用 print + 退出码汇报，不做日志框架；调用方（构建闸/MCP）读退出码与 stdout。
# - 注释保留契约类约束（公告/合同两套 Schema、文件名前缀与 template_id 的关系）。
