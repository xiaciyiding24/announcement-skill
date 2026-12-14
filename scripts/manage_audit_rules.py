#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义审核规则管理 CLI。

管理 rules/custom-rules.json，让用户不改代码就能增加自己的审核项。
规则 schema 与对话式添加方式见 references/custom-audit-rules.md。

用法：
    python manage_audit_rules.py list [--institution <类型>] [--all]
    python manage_audit_rules.py add --id USER-003 --name "须留电话" \
        --type required_regex --pattern "联系电话[:：]" \
        --severity 错误 --message "缺联系电话" [--suggestion ...] [--basis ...] \
        [--institution listed-company] [--template <id>] [--region 全文]
    python manage_audit_rules.py add --file <rule.json>      # 对话式向导生成的规则直接入库
    python manage_audit_rules.py remove --id USER-003
    python manage_audit_rules.py enable  --id USER-003
    python manage_audit_rules.py disable --id USER-003
    python manage_audit_rules.py test --id USER-003 --input <公告.md>
    python manage_audit_rules.py export --output <备份.json>
    python manage_audit_rules.py presets                         # 列出预设
    python manage_audit_rules.py preset --name strict-disclosure  # 加载预设
    python manage_audit_rules.py batch-test --input <dir>        # 批量测试

退出码：0 = 成功，1 = 业务失败（规则不存在/校验不通过等），2 = 参数错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR  # noqa: E402

RULES_PATH = SKILL_DIR / "rules" / "custom-rules.json"

VALID_TYPES = (
    "forbidden_keyword", "required_keyword", "forbidden_regex", "required_regex",
    "length", "numeric_range", "date_order", "pair",
    "number_consistency", "required_block", "count_range",
)
VALID_SEVERITIES = ("错误", "警告", "建议")
VALID_REGIONS = ("全文", "标题", "正文", "文末")

# 各类型必需的字段
REQUIRED_FIELDS = {
    "forbidden_keyword": ("keywords",),
    "required_keyword": ("keywords",),
    "forbidden_regex": ("pattern",),
    "required_regex": ("pattern",),
    "length": (),
    "numeric_range": ("pattern",),
    "date_order": ("earlier_pattern", "later_pattern"),
    "pair": ("if_pattern", "then_pattern"),
    "number_consistency": ("patterns",),
    "required_block": ("keywords",),
    "count_range": ("keyword",),
}
REGEX_FIELDS = ("pattern", "earlier_pattern", "later_pattern", "if_pattern", "then_pattern")


def _out(msg):
    print(msg)


def load_store() -> dict:
    if not RULES_PATH.exists():
        return {"_说明": "用户自定义审核规则库", "rules": []}
    try:
        data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise SystemExit(f"[rules] ✗ 规则文件解析失败: {RULES_PATH} ({e})")
    if not isinstance(data, dict):
        raise SystemExit("[rules] ✗ 规则文件顶层必须是 object")
    data.setdefault("rules", [])
    return data


def save_store(data: dict) -> None:
    RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
    RULES_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_rule(rule: dict) -> list[str]:
    """校验单条规则，返回错误信息列表（空列表 = 通过）。"""
    errs = []
    if not rule.get("id"):
        errs.append("缺少 id")
    if not rule.get("name"):
        errs.append("缺少 name")
    rtype = rule.get("type")
    if rtype not in VALID_TYPES:
        errs.append(f"type 无效：{rtype!r}（有效值：{'/'.join(VALID_TYPES)}）")
    else:
        for f in REQUIRED_FIELDS[rtype]:
            if not rule.get(f):
                errs.append(f"type={rtype} 缺少必需字段 {f}")
        if rtype == "length" and rule.get("min") is None and rule.get("max") is None:
            errs.append("type=length 至少需要 min 或 max 之一")
        if rtype == "numeric_range" and rule.get("min") is None and rule.get("max") is None:
            errs.append("type=numeric_range 至少需要 min 或 max 之一")
    sev = rule.get("severity")
    if sev not in VALID_SEVERITIES:
        errs.append(f"severity 无效：{sev!r}（有效值：{'/'.join(VALID_SEVERITIES)}）")
    if not rule.get("message"):
        errs.append("缺少 message")
    region = (rule.get("scope") or {}).get("region", "全文")
    if region not in VALID_REGIONS:
        errs.append(f"scope.region 无效：{region!r}（有效值：{'/'.join(VALID_REGIONS)}）")
    for f in REGEX_FIELDS:
        v = rule.get(f)
        if v:
            try:
                re.compile(v)
            except re.error as e:
                errs.append(f"{f} 正则无法编译：{e}")
    if rule.get("keywords") is not None and not isinstance(rule["keywords"], list):
        errs.append("keywords 必须是数组")
    # number_consistency 的 patterns 是正则数组（至少 2 个）
    pats = rule.get("patterns")
    if pats is not None:
        if not isinstance(pats, list) or len(pats) < 2:
            errs.append("patterns 必须是至少 2 个正则的数组")
        else:
            for p in pats:
                try:
                    re.compile(p)
                except re.error as e:
                    errs.append(f"patterns 正则无法编译：{e}")
    if rtype == "count_range" and rule.get("min") is None and rule.get("max") is None:
        errs.append("type=count_range 至少需要 min 或 max 之一")
    return errs


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #

def cmd_list(args) -> int:
    store = load_store()
    rules = store.get("rules", [])
    if args.institution:
        rules = [r for r in rules
                 if not (r.get("scope") or {}).get("institution")
                 or args.institution in (r.get("scope") or {}).get("institution", [])]
    if not args.all:
        rules = [r for r in rules if r.get("enabled") is not False]

    if not rules:
        _out("（无自定义规则）")
        _out(f"规则库: {RULES_PATH}")
        _out("用 `manage_audit_rules.py add --help` 查看如何添加。")
        return 0

    _out(f"自定义审核规则（共 {len(rules)} 条，规则库 {RULES_PATH}）")
    _out("-" * 72)
    for r in rules:
        state = "启用" if r.get("enabled") is not False else "停用"
        scope = r.get("scope") or {}
        inst = "、".join(scope.get("institution") or []) or "全部机构"
        _out(f"[{r.get('id')}] {r.get('name')}   （{state}｜{r.get('severity')}）")
        _out(f"    类型: {r.get('type')}   范围: {scope.get('region', '全文')}   机构: {inst}")
        detail = (r.get("pattern") or "、".join(r.get("keywords") or [])
                  or f"min={r.get('min')} max={r.get('max')}")
        _out(f"    条件: {detail}")
        _out(f"    提示: {r.get('message')}")
        _out("")
    return 0


def _build_rule_from_args(args) -> dict:
    rule = {
        "id": args.id,
        "enabled": True,
        "name": args.name,
        "type": args.type,
        "severity": args.severity,
        "message": args.message,
        "suggestion": args.suggestion or "",
        "basis": args.basis or f"用户自定义规则 {args.id}",
        "scope": {
            "institution": args.institution or [],
            "template": args.template or [],
            "region": args.region,
        },
    }
    if args.pattern:
        rule["pattern"] = args.pattern
    if getattr(args, "patterns", None):
        rule["patterns"] = args.patterns
    if args.keywords:
        rule["keywords"] = args.keywords
    if getattr(args, "keyword", None):
        rule["keyword"] = args.keyword
    if args.match:
        rule["match"] = args.match
    if args.target:
        rule["target"] = args.target
    if args.min is not None:
        rule["min"] = args.min
    if args.max is not None:
        rule["max"] = args.max
    if args.earlier_pattern:
        rule["earlier_pattern"] = args.earlier_pattern
    if args.later_pattern:
        rule["later_pattern"] = args.later_pattern
    if args.if_pattern:
        rule["if_pattern"] = args.if_pattern
    if args.then_pattern:
        rule["then_pattern"] = args.then_pattern
    return rule


def cmd_add(args) -> int:
    store = load_store()

    if args.file:
        p = Path(args.file)
        if not p.exists():
            _out(f"[rules] ✗ 规则文件不存在: {args.file}")
            return 1
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            _out(f"[rules] ✗ 规则文件解析失败: {e}")
            return 1
        if isinstance(payload, dict) and "rules" in payload:
            incoming = payload["rules"]
        elif isinstance(payload, dict):
            incoming = [payload]
        elif isinstance(payload, list):
            incoming = payload
        else:
            _out("[rules] ✗ 规则文件格式无法识别（应为规则对象、规则数组或含 rules 的对象）")
            return 1
    else:
        if not (args.id and args.name and args.type and args.severity and args.message):
            _out("[rules] ✗ 缺少必需参数：--id --name --type --severity --message"
                 "（或改用 --file 从 JSON 导入）")
            return 2
        incoming = [_build_rule_from_args(args)]

    added, updated, failed = 0, 0, 0
    for rule in incoming:
        if not isinstance(rule, dict):
            _out("[rules] ✗ 跳过非对象规则条目")
            failed += 1
            continue
        rule.setdefault("enabled", True)
        rule.setdefault("scope", {"institution": [], "template": [], "region": "全文"})
        errs = validate_rule(rule)
        if errs:
            _out(f"[rules] ✗ 规则 {rule.get('id', '?')} 校验不通过：")
            for e in errs:
                _out(f"        - {e}")
            failed += 1
            continue
        idx = next((i for i, r in enumerate(store["rules"])
                    if r.get("id") == rule["id"]), None)
        if idx is None:
            store["rules"].append(rule)
            added += 1
            _out(f"[rules] ✓ 已添加 {rule['id']}（{rule['name']}）")
        else:
            _out(f"[rules] ⚠ 规则已存在，将覆盖: {rule['id']}（原名『"
                 f"{store['rules'][idx].get('name')}』）")
            store["rules"][idx] = rule
            updated += 1
            _out(f"[rules] ✓ 已更新 {rule['id']}（{rule['name']}）")

    if added or updated:
        save_store(store)
        _out(f"[rules] 规则库已保存: {RULES_PATH}")
    _out(f"[rules] 汇总：新增 {added}，更新 {updated}，失败 {failed}")
    return 1 if failed and not (added or updated) else 0


def cmd_remove(args) -> int:
    store = load_store()
    before = len(store["rules"])
    store["rules"] = [r for r in store["rules"] if r.get("id") != args.id]
    if len(store["rules"]) == before:
        _out(f"[rules] ✗ 未找到规则: {args.id}")
        return 1
    save_store(store)
    _out(f"[rules] ✓ 已删除规则: {args.id}")
    return 0


def _set_enabled(rule_id: str, enabled: bool) -> int:
    store = load_store()
    for r in store["rules"]:
        if r.get("id") == rule_id:
            r["enabled"] = enabled
            save_store(store)
            _out(f"[rules] ✓ 规则 {rule_id} 已{'启用' if enabled else '停用'}")
            return 0
    _out(f"[rules] ✗ 未找到规则: {rule_id}")
    return 1


def cmd_enable(args) -> int:
    return _set_enabled(args.id, True)


def cmd_disable(args) -> int:
    return _set_enabled(args.id, False)


def cmd_test(args) -> int:
    """把单条规则跑在指定公告上，快速验证规则是否按预期命中。"""
    store = load_store()
    rule = next((r for r in store["rules"] if r.get("id") == args.id), None)
    if rule is None:
        _out(f"[rules] ✗ 未找到规则: {args.id}")
        return 1
    errs = validate_rule(rule)
    if errs:
        _out(f"[rules] ✗ 规则 {args.id} 本身校验不通过：")
        for e in errs:
            _out(f"        - {e}")
        return 1

    inp = Path(args.input)
    if not inp.exists():
        _out(f"[rules] ✗ 输入文件不存在: {args.input}")
        return 1

    import audit_announcement as aa

    doc, _doc_issues, _meta = aa.load_input(inp)
    lines = doc["content"].splitlines()
    title = aa.detect_title(doc, lines)
    institution = args.institution or aa.infer_institution(
        title, doc["content"], doc.get("stock_code", ""))

    # 临时强制启用该条，忽略 enabled 状态，便于测试
    probe = dict(rule)
    probe["enabled"] = True
    issues = aa.check_custom(doc, lines, title, [probe], institution, None, None)

    _out(f"规则: [{rule['id']}] {rule['name']}（type={rule['type']}, "
         f"severity={rule['severity']}）")
    _out(f"公告: {inp}（机构类型 {institution}）")
    _out("-" * 60)
    if not issues:
        _out("✓ 未命中（该公告通过此条规则）")
    else:
        _out(f"命中 {len(issues)} 处：")
        for n, it in enumerate(issues, 1):
            loc = f"第 {it['line']} 行" if it["line"] else "-"
            _out(f"  {n}. [{it['severity']}] {loc} {it['message']}")
    return 0


def cmd_export(args) -> int:
    store = load_store()
    Path(args.output).write_text(
        json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    _out(f"[rules] ✓ 已导出 {len(store.get('rules', []))} 条规则到: {args.output}")
    return 0


# --------------------------------------------------------------------------- #


def cmd_presets(args) -> int:
    """列出所有可用预设。"""
    from _paths import SKILL_DIR as sd
    preset_path = sd / "rules" / "rule-presets.json"
    if not preset_path.exists():
        _out("[preset] 预设文件不存在")
        return 1
    data = json.loads(preset_path.read_text(encoding="utf-8"))
    presets = data.get("presets", {})
    if not presets:
        _out("（无预设）")
        return 0
    _out(f"可用预设（共 {len(presets)} 个）")
    _out("-" * 60)
    for pid, pdata in presets.items():
        _out(f"[{pid}] {pdata.get('name')}")
        _out(f"      {pdata.get('description')}")
        rule_count = len(pdata.get('rules', []))
        _out(f"      规则数: {rule_count}")
        _out("")
    return 0


def cmd_preset_apply(args) -> int:
    """应用预设规则。"""
    from _paths import SKILL_DIR as sd
    preset_path = sd / "rules" / "rule-presets.json"
    if not preset_path.exists():
        _out("[preset] 预设文件不存在")
        return 1
    data = json.loads(preset_path.read_text(encoding="utf-8"))
    presets = data.get("presets", {})
    if args.name not in presets:
        _out(f"[preset] 预设不存在: {args.name}")
        available = ', '.join(presets.keys())
        _out(f"可用: {available}")
        return 1
    preset = presets[args.name]
    store = load_store()
    added = updated = skipped = 0
    for rule in preset.get("rules", []):
        if args.dry_run:
            _out(f"  [预览] {rule.get('id')} ({rule.get('name')})")
            continue
        errs = validate_rule(rule)
        if errs:
            reason = '; '.join(errs)
            _out(f"[preset] 跳过 {rule.get('id')}: {reason}")
            skipped += 1
            continue
        idx = next((i for i, r in enumerate(store["rules"])
                    if r.get("id") == rule["id"]), None)
        if idx is None:
            store["rules"].append(rule)
            added += 1
        else:
            _out(f"[preset] 规则已存在，跳过: {rule['id']}")
            skipped += 1
    if added and not args.dry_run:
        save_store(store)
    _out(f"[preset] 预设 '{args.name}': 新增 {added}, 跳过 {skipped}")
    return 0


def cmd_batch_test(args) -> int:
    """批量测试：对目录中所有公告运行启用的自定义规则。"""
    import audit_announcement as aa
    inp_dir = Path(args.input)
    if not inp_dir.is_dir():
        _out(f"[batch] 目录不存在: {args.input}")
        return 1
    md_files = sorted(inp_dir.glob("*.md")) + sorted(inp_dir.glob("*.txt"))
    if not md_files:
        _out(f"[batch] 目录中无 .md/.txt 文件: {args.input}")
        return 0
    store = load_store()
    active_rules = [r for r in store.get("rules", []) if r.get("enabled") is not False]
    if not active_rules:
        _out("[batch] 无启用的自定义规则")
        return 0
    total_hits = 0
    for f in md_files:
        doc, _, _ = aa.load_input(str(f))
        lines = doc["content"].splitlines()
        title = aa.detect_title(doc, lines)
        inst = args.institution or aa.infer_institution(
            title, doc["content"], doc.get("stock_code", ""))
        issues = aa.check_custom(doc, lines, title, active_rules, inst, None, None)
        if issues:
            total_hits += len(issues)
            _out(f"  {f.name}: {len(issues)} 处命中")
            if args.verbose:
                for it in issues:
                    _out(f"    [{it['rule_id']}] {it['message'][:60]}")
    _out(f"[batch] 总计: {len(md_files)} 文件, {total_hits} 处命中")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="自定义审核规则管理")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="列出规则")
    p_list.add_argument("--institution", help="只看对该机构类型生效的规则")
    p_list.add_argument("--all", action="store_true", help="包含已停用的规则")
    p_list.set_defaults(func=cmd_list)

    p_add = sub.add_parser("add", help="添加或更新规则")
    p_add.add_argument("--file", help="从 JSON 文件导入（对话式向导生成的规则）")
    p_add.add_argument("--id")
    p_add.add_argument("--name")
    p_add.add_argument("--type", choices=VALID_TYPES)
    p_add.add_argument("--severity", choices=VALID_SEVERITIES)
    p_add.add_argument("--message")
    p_add.add_argument("--suggestion")
    p_add.add_argument("--basis")
    p_add.add_argument("--region", choices=VALID_REGIONS, default="全文")
    p_add.add_argument("--institution", nargs="*", help="机构类型白名单，不给=全部机构")
    p_add.add_argument("--template", nargs="*", help="模板 id 白名单，不给=全部模板")
    p_add.add_argument("--pattern")
    p_add.add_argument("--patterns", nargs="*",
                       help="number_consistency：至少 2 个正则，各含一个捕获组")
    p_add.add_argument("--keyword", help="count_range：目标关键词")
    p_add.add_argument("--keywords", nargs="*")
    p_add.add_argument("--match", choices=("any", "all"))
    p_add.add_argument("--target", choices=("title", "body", "paragraph"))
    p_add.add_argument("--min", type=float)
    p_add.add_argument("--max", type=float)
    p_add.add_argument("--earlier-pattern", dest="earlier_pattern")
    p_add.add_argument("--later-pattern", dest="later_pattern")
    p_add.add_argument("--if-pattern", dest="if_pattern")
    p_add.add_argument("--then-pattern", dest="then_pattern")
    p_add.set_defaults(func=cmd_add)

    p_rm = sub.add_parser("remove", help="删除规则")
    p_rm.add_argument("--id", required=True)
    p_rm.set_defaults(func=cmd_remove)

    p_en = sub.add_parser("enable", help="启用规则")
    p_en.add_argument("--id", required=True)
    p_en.set_defaults(func=cmd_enable)

    p_di = sub.add_parser("disable", help="停用规则")
    p_di.add_argument("--id", required=True)
    p_di.set_defaults(func=cmd_disable)

    p_test = sub.add_parser("test", help="在指定公告上试跑单条规则")
    p_test.add_argument("--id", required=True)
    p_test.add_argument("--input", required=True)
    p_test.add_argument("--institution")
    p_test.set_defaults(func=cmd_test)

    p_ex = sub.add_parser("export", help="导出规则库")
    p_ex.add_argument("--output", required=True)
    p_ex.set_defaults(func=cmd_export)

    p_ps = sub.add_parser("presets", help="列出所有预设")
    p_ps.set_defaults(func=cmd_presets)

    p_pa = sub.add_parser("preset", help="应用预设")
    p_pa.add_argument("--name", required=True, help="预设名称")
    p_pa.add_argument("--dry-run", action="store_true", help="仅预览")
    p_pa.set_defaults(func=cmd_preset_apply)

    p_bt = sub.add_parser("batch-test", help="批量测试")
    p_bt.add_argument("--input", required=True, help="公告目录")
    p_bt.add_argument("--institution", help="机构类型")
    p_bt.add_argument("--verbose", "-v", action="store_true")
    p_bt.set_defaults(func=cmd_batch_test)

    return parser


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
