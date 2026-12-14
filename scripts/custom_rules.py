#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用户自定义审核规则的共享求值器。

公告引擎与合同引擎共用这一套规则语义，避免两边各自实现导致"文档写了 11 种
类型、合同引擎只认 2 种"的漂移。规则写法与字段说明见
`rules/custom-rules.json` 的 `_schema` 和 `references/custom-audit-rules.md`。

对外接口：
    load_rules(path)                  -> list[dict]
    evaluate_rules(rules, lines, ...) -> list[issue dict]
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True

SEV_ERROR = "错误"
SEV_WARN = "警告"
SEV_INFO = "建议"
SEVERITIES = (SEV_ERROR, SEV_WARN, SEV_INFO)

G_USER = "自定义"

VALID_CUSTOM_TYPES = (
    "forbidden_keyword", "required_keyword", "forbidden_regex", "required_regex",
    "length", "numeric_range", "date_order", "pair",
    "number_consistency", "required_block", "count_range",
)

# 判定"文末"时截取的行数
SIGN_TAIL_LINES = 12

_DATE_RES = (
    re.compile(r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日'),
    re.compile(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})'),
)

_HEADING_RES = (
    re.compile(r"^#{1,6}\s+"),
    re.compile(r"^[一二三四五六七八九十]+、"),
    re.compile(r"^（?[一二三四五六七八九十]+）?[、.：:]"),
    re.compile(r"^\d+[.、]"),
)


def make_issue(rule_id, severity, line, message, suggestion="", basis="",
               group="", semantic=False, context=""):
    """构造一条审核问题（与两个审核引擎的 issue 结构保持一致）。"""
    result = {
        "rule_id": rule_id,
        "severity": severity,
        "line": line,
        "message": message,
        "suggestion": suggestion,
        "basis": basis,
        "group": group,
        "semantic": semantic,
    }
    if context:
        result["context"] = context
    return result


def load_rules(path):
    """读取规则文件，只返回规则数组；文件缺失/损坏返回空列表。"""
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if isinstance(cfg, list):
        return [r for r in cfg if isinstance(r, dict)]
    if not isinstance(cfg, dict):
        return []
    return [r for r in (cfg.get("rules") or []) if isinstance(r, dict)]


def line_of_match(lines, needle):
    if not needle:
        return None
    for i, line in enumerate(lines or [], 1):
        if needle in line:
            return i
    return None


def normalize_number(num_str, unit_str=""):
    """归一化数字串 + 单位到统一基准。

    千分位与空格会被去掉；万元/万份/万股 ×1e4，亿元/亿股 ×1e8。
    无法解析返回 None。
    """
    s = re.sub(r"[,\s]", "", str(num_str))
    try:
        val = float(s)
    except (TypeError, ValueError):
        return None
    u = (unit_str or "").strip()
    if u in ("万元", "万份", "万股"):
        val *= 1e4
    elif u in ("亿元", "亿股"):
        val *= 1e8
    return round(val, 6)


def split_paragraphs(text):
    """按空行切分段落，返回 [(起始行号, 段落文本)]。"""
    paras = []
    buf, start = [], None
    for i, line in enumerate((text or "").splitlines(), 1):
        if line.strip():
            if start is None:
                start = i
            buf.append(line.strip())
        else:
            if buf:
                paras.append((start, " ".join(buf)))
            buf, start = [], None
    if buf:
        paras.append((start, " ".join(buf)))
    return paras


def find_date(text):
    """从片段里取第一个合法日期；非法日期（如 2 月 30 日）返回 None。"""
    for rx in _DATE_RES:
        m = rx.search(text or "")
        if not m:
            continue
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
    return None


def heading_lines(lines):
    """标题行 = markdown 标题 / 中文序号标题 / 数字序号标题 的短行。"""
    out = []
    for l in lines or []:
        s = l.strip()
        if not s or len(s) > 40:
            continue
        if any(rx.match(s) for rx in _HEADING_RES):
            out.append(s)
    return out


def region_text(region, lines, title):
    """按 scope.region 取出待检文本。"""
    lines = lines or []
    if region == "标题":
        return title or ""
    if region == "文末":
        return "\n".join(lines[-SIGN_TAIL_LINES:])
    if region == "正文":
        body = [l for l in lines if l.strip() and l.strip() != (title or "").strip()]
        return "\n".join(body)
    return "\n".join(lines)


def _compile(rule, key):
    """取 rule[key] 并编译；缺失或非法正则交由上层捕获。"""
    pattern = rule.get(key)
    if not pattern:
        raise ValueError(f"缺少 {key}")
    return re.compile(pattern)


def _run_rule(rule, rtype, rid, sev, name, msg, sug, basis, text, lines, title):
    out = []

    if rtype == "forbidden_keyword":
        for kw in rule.get("keywords") or []:
            if kw and kw in text:
                out.append(make_issue(
                    rid, sev, line_of_match(lines, kw),
                    f"{msg}（命中『{kw}』）",
                    suggestion=sug, basis=basis, group=G_USER,
                    context=f"命中词：{kw}"))

    elif rtype == "required_keyword":
        kws = [k for k in (rule.get("keywords") or []) if k]
        mode = rule.get("match", "any")
        hits = [k for k in kws if k in text]
        missing = [k for k in kws if k not in text]
        failed = (not hits) if mode == "any" else bool(missing)
        if kws and failed:
            detail = ("全部缺失" if mode == "any" and not hits
                      else f"缺少『{'、'.join(missing)}』")
            out.append(make_issue(
                rid, sev, None, f"{msg}（{detail}）",
                suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "forbidden_regex":
        m = _compile(rule, "pattern").search(text)
        if m:
            out.append(make_issue(
                rid, sev, line_of_match(lines, m.group(0)),
                f"{msg}（命中『{m.group(0)[:40]}』）",
                suggestion=sug, basis=basis, group=G_USER,
                context=f"命中：{m.group(0)[:40]}"))

    elif rtype == "required_regex":
        if not _compile(rule, "pattern").search(text):
            out.append(make_issue(
                rid, sev, None, msg, suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "length":
        target = rule.get("target", "body")
        if target == "title":
            samples = [("标题", title or "")]
        elif target == "paragraph":
            samples = [(f"第 {ln} 行段落", p) for ln, p in split_paragraphs(text)]
        else:
            samples = [("正文", text)]
        lo, hi = rule.get("min"), rule.get("max")
        for label, s in samples:
            n = len(re.sub(r"\s", "", s))
            if lo is not None and n < lo:
                out.append(make_issue(
                    rid, sev, None, f"{msg}（{label}字数 {n} < 下限 {lo}）",
                    suggestion=sug, basis=basis, group=G_USER))
            if hi is not None and n > hi:
                out.append(make_issue(
                    rid, sev, None, f"{msg}（{label}字数 {n} > 上限 {hi}）",
                    suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "numeric_range":
        rx = _compile(rule, "pattern")
        lo, hi = rule.get("min"), rule.get("max")
        for m in rx.finditer(text):
            raw = m.group(1) if m.groups() else m.group(0)
            try:
                val = float(str(raw).replace(",", ""))
            except (TypeError, ValueError):
                continue
            if (lo is not None and val < lo) or (hi is not None and val > hi):
                bound = f"[{lo if lo is not None else '-∞'}, {hi if hi is not None else '+∞'}]"
                out.append(make_issue(
                    rid, sev, line_of_match(lines, m.group(0)),
                    f"{msg}（数值 {raw} 超出范围 {bound}）",
                    suggestion=sug, basis=basis, group=G_USER,
                    context=f"命中：{m.group(0)[:40]}"))

    elif rtype == "date_order":
        m1 = _compile(rule, "earlier_pattern").search(text)
        m2 = _compile(rule, "later_pattern").search(text)
        if m1 and m2:
            d1 = find_date(m1.group(1) if m1.groups() else m1.group(0))
            d2 = find_date(m2.group(1) if m2.groups() else m2.group(0))
            if d1 and d2 and d1 > d2:
                out.append(make_issue(
                    rid, sev, None, f"{msg}（{d1} 晚于 {d2}）",
                    suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "pair":
        m = _compile(rule, "if_pattern").search(text)
        if m and not _compile(rule, "then_pattern").search(text):
            out.append(make_issue(
                rid, sev, line_of_match(lines, m.group(0)),
                f"{msg}（出现『{m.group(0)[:30]}』但缺少配套内容）",
                suggestion=sug, basis=basis, group=G_USER,
                context=f"命中：{m.group(0)[:30]}"))

    elif rtype == "number_consistency":
        # patterns: 含捕获组的正则数组（>=2）；各处归一化后的数值应一致。
        # 若正则有第二个捕获组（单位），用它做万/亿换算，否则 "5000万股"
        # 与 "5亿股" 会被当成两个不同数值误报。
        pats = [p for p in (rule.get("patterns") or []) if p]
        if len(pats) < 2:
            raise ValueError("number_consistency 至少需要 2 个 patterns")
        samples = []
        for p in pats:
            rx = re.compile(p)
            for i, line in enumerate(lines or [], 1):
                for m in rx.finditer(line):
                    groups = [g for g in m.groups() if g]
                    if not groups:
                        continue
                    unit = groups[1] if len(groups) >= 2 else ""
                    v = normalize_number(groups[0], unit)
                    if v is not None:
                        samples.append((v, m.group(0), i))
        if len(samples) >= 2 and len({s[0] for s in samples}) > 1:
            detail = "；".join(f"『{raw[:30]}』(第{ln}行)" for _, raw, ln in samples)
            out.append(make_issue(
                rid, sev, samples[0][2], f"{msg}（{detail}）",
                suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "required_block":
        kws = [k for k in (rule.get("keywords") or []) if k]
        if not kws:
            raise ValueError("required_block 缺少 keywords")
        head = "\n".join(heading_lines(lines))
        if not any(k in head for k in kws):
            out.append(make_issue(
                rid, sev, None, msg, suggestion=sug, basis=basis, group=G_USER))

    elif rtype == "count_range":
        kw = rule.get("keyword", "")
        if not kw:
            raise ValueError("count_range 缺少 keyword")
        n = text.count(kw)
        lo, hi = rule.get("min"), rule.get("max")
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            bound = (f"[{lo if lo is not None else '-∞'}, "
                     f"{hi if hi is not None else '+∞'}]")
            out.append(make_issue(
                rid, sev, None,
                f"{msg}（『{kw}』出现 {n} 次，超出范围 {bound}）",
                suggestion=sug, basis=basis, group=G_USER))

    return out


def evaluate_rules(rules, lines, title="", institution="", template_id="",
                   report_unknown_scope=False):
    """执行用户自定义规则。任何单条规则出错只跳过该条，不影响整体审核。

    report_unknown_scope=True 时，机构/模板白名单无法判定（机构类型未识别）
    的规则会额外给出一条说明，而不是静默失效。
    """
    issues = []
    lines = lines if lines is not None else (title or "").splitlines()
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        rid = str(rule.get("id") or "USER-?")
        if rule.get("enabled") is False:
            continue
        rtype = rule.get("type")
        if rtype not in VALID_CUSTOM_TYPES:
            issues.append(make_issue(
                rid, SEV_INFO, None,
                f"自定义规则类型无效：{rtype!r}（有效值：{'/'.join(VALID_CUSTOM_TYPES)}）",
                suggestion="修正 custom-rules.json 中该规则的 type 字段",
                basis="规则配置错误", group=G_USER))
            continue

        scope = rule.get("scope") or {}
        inst_wl = scope.get("institution") or []
        tpl_wl = scope.get("template") or []
        if inst_wl and institution not in inst_wl:
            if report_unknown_scope and not institution:
                issues.append(make_issue(
                    rid, SEV_INFO, None,
                    f"自定义规则『{rule.get('name', rid)}』按机构类型生效，"
                    f"但本次未识别机构类型，已跳过",
                    suggestion="传入 --template 或在规则里清空 scope.institution",
                    basis="规则配置提示", group=G_USER))
            continue
        if tpl_wl and (template_id or "") not in tpl_wl:
            if report_unknown_scope and not template_id:
                issues.append(make_issue(
                    rid, SEV_INFO, None,
                    f"自定义规则『{rule.get('name', rid)}』按模板生效，"
                    f"但本次未指定模板 id，已跳过",
                    suggestion="传入 --template 或在规则里清空 scope.template",
                    basis="规则配置提示", group=G_USER))
            continue

        text = region_text(scope.get("region", "全文"), lines, title)
        sev = rule.get("severity", SEV_WARN)
        if sev not in SEVERITIES:
            sev = SEV_WARN
        name = rule.get("name", rid)
        msg = rule.get("message") or f"自定义规则『{name}』命中"
        sug = rule.get("suggestion", "")
        basis = rule.get("basis", "") or f"用户自定义规则 {rid}：{name}"

        try:
            issues.extend(_run_rule(
                rule, rtype, rid, sev, name, msg, sug, basis, text, lines, title))
        except re.error as e:
            issues.append(make_issue(
                rid, SEV_INFO, None,
                f"自定义规则『{name}』的正则无效，已跳过：{e}",
                suggestion="修正该规则的 pattern 字段",
                basis="规则配置错误", group=G_USER))
        except Exception as e:  # pragma: no cover - 配置异常兜底
            issues.append(make_issue(
                rid, SEV_INFO, None,
                f"自定义规则『{name}』执行失败，已跳过：{e}",
                suggestion="检查该规则的字段配置是否完整",
                basis="规则配置错误", group=G_USER))
    return issues
