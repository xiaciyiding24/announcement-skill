#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""公告逻辑、措辞、相关性与格式审核（确定性规则引擎，无 LLM 依赖）。

对 .md/.txt/.json/.docx/.pdf 公告做九组确定性检查：

1. 完整性 COMP：占位符残留 / 无标题 / 无落款日期 / 模板必填字段缺失
2. 逻辑   LOG ：日期先后 / 出席人数 / 表决票数 / 报告期 / 百分比越界 / 金额大小写 / 三会矛盾 / 审议权限
3. 日期   DATE：落款日期与正文日期冲突 / 无效日期 / 期间倒置 / 格式统一
4. 措辞   WORD：口语化 / 夸大 / 模糊 / 错别字 / 标点 / 人称 / 称谓一致 / 空格 / 法律引用 / 单位混用
5. 相关性 REL ：模板残留 / 编辑痕迹 / 网页残渣 / AI痕迹 / 个人信息 / 串稿 / 离题段落 / 重复段落
6. 格式   FMT ：证券代码 / 公告编号 / 标题字样 / markdown 表格列数
7. 合规   SEC ：rules/sensitive-words.json（按机构类型合并词组）
8. 文档格式 DOC：Word/PDF 格式错误与乱码（仅 .docx/.pdf 输入时生效）
9. 自定义 USER：rules/custom-rules.json 中用户自定义的规则

规则开关与机构类型→敏感词组映射见 rules/audit-rules.json。
规则引擎覆盖不到的语义问题（离题、论证矛盾、措辞得体性）由 --semantic-brief
输出复核简报，交 Claude 按 references/custom-audit-rules.md 做第二层复核。

用法：
    python audit_announcement.py --input <公告.md|.txt|.json|.docx|.pdf>
        [--template <模板id>] [--institution <机构类型>]
        [--data <data.json>] [--preset <预设id>]
        [--custom-rules <额外规则.json>] [--no-custom-rules]
        [--output <报告.json>] [--semantic-brief <简报.md>]

退出码：0 = 无错误级问题（可能有警告/建议），1 = 存在错误级问题，2 = 参数/文件错误。
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import text_quality as tq  # noqa: E402
# 金额解析与合同引擎共用一套（audit_contract 只依赖 _paths/text_quality/custom_rules，
# 不存在循环导入）。公告侧原先自带正则只认 "万元"，亿元金额完全匹配不到。
from audit_contract import (  # noqa: E402
    ARABIC_AMOUNT_RE,
    CN_AMOUNT_RE,
    _ARABIC_SCALE,
    cn_amount_to_number,
)
# 自定义规则求值器与合同引擎共用，公告侧不再自己实现一份。
import custom_rules as cr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates"
RULES_DIR = ROOT / "rules"
RULES_PATH = RULES_DIR / "audit-rules.json"
SENSITIVE_PATH = RULES_DIR / "sensitive-words.json"
WORDING_PATH = RULES_DIR / "wording-rules.json"
IRRELEVANCE_PATH = RULES_DIR / "irrelevance-rules.json"
CUSTOM_PATH = RULES_DIR / "custom-rules.json"
LOG_BALANCE_PATH = RULES_DIR / "logic-balance.json"

SEV_ERROR = "错误"
SEV_WARN = "警告"
SEV_INFO = "建议"
SEVERITIES = (SEV_ERROR, SEV_WARN, SEV_INFO)

G_COMP, G_LOG, G_DATE, G_WORD = "完整性", "逻辑", "日期", "措辞"
G_REL, G_FMT, G_SEC, G_DOC, G_USER = "相关性", "格式", "合规", "文档格式", "自定义"

RULE_GROUPS = (G_COMP, G_LOG, G_DATE, G_WORD, G_REL, G_FMT, G_SEC, G_DOC, G_USER)

# 落款区域行数
SIGN_TAIL_LINES = 15

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def find_date(text):
    """从文本中提取第一个可解析日期（含中文数字日期），返回 date 或 None。"""
    return tq.parse_date_loose(text or "")


def find_all_dates(text):
    """从文本中提取所有日期，返回 tq.find_all_dates 的结果。"""
    return tq.find_all_dates(text or "")



def make_issue(rule_id, severity, line, message, suggestion="", basis="",
               group="", semantic=False, context=""):
    """构造一条审核问题。

    semantic=True 表示该项需要语义复核（会被写入 --semantic-brief 简报）。
    context 用于提供额外的上下文信息（如命中的具体文本片段）。
    """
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


RULE_LOAD_FAILURES = []


def _load_json(path, default=None):
    """容错读取 JSON 配置，失败时告警并返回 default。

    失败原因记进 RULE_LOAD_FAILURES，最终报告会出一条 警告 级问题：
    规则文件没加载成功却输出"通过"，等于给出未经完整校验的结论。
    原先这里用 raise SystemExit —— MCP 宿主里 except Exception 抓不到 SystemExit，
    缺文件会直接打死 stdio 服务进程。
    """
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        RULE_LOAD_FAILURES.append(f"规则文件缺失：{path}")
        if default is None:
            raise ValueError(f"[audit] 规则文件缺失: {path}")
        return default
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        RULE_LOAD_FAILURES.append(f"规则文件解析失败：{path}（{e}）")
        print(f"[audit] ⚠ 规则文件解析失败，已跳过该组规则: {path} ({e})", file=sys.stderr)
        return default if default is not None else {}


# ---------------------------------------------------------------------------
# 输入解析（.md/.txt 直读；.json 统一 schema；.docx/.pdf 路由到 audit_document）
# ---------------------------------------------------------------------------

def load_input(path, preset_id=None):
    """读取公告内容。

    返回 (doc, doc_issues, doc_meta)：
      doc       = {"title","content","stock_code","publish_date"}
      doc_issues= .docx/.pdf 的文档级问题（其他格式为空）
      doc_meta  = 文档元信息（页数/字数等）
    """
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"[audit] ✗ 输入文件不存在: {path}")
    suffix = p.suffix.lower()

    if suffix in (".docx", ".pdf"):
        try:
            import audit_document
        except Exception as e:  # pragma: no cover - 依赖环境
            raise SystemExit(f"[audit] ✗ 文档审核模块加载失败: {e}")
        text, issues, meta = audit_document.extract_text_and_issues(p, preset_id)
        for it in issues:
            it.setdefault("group", G_DOC)
            it.setdefault("semantic", False)
        doc = {"title": "", "content": text, "stock_code": "", "publish_date": ""}
        return doc, issues, meta

    if suffix == ".json":
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise SystemExit(f"[audit] ✗ 输入 JSON 解析失败: {e}")
        if not isinstance(raw, dict):
            raise SystemExit("[audit] ✗ 输入 JSON 顶层必须是 object")
        title = raw.get("title") or raw.get("标题") or ""
        content = (raw.get("content_markdown") or raw.get("原文markdown")
                   or raw.get("正文markdown") or raw.get("正文") or "")
        stock_code = raw.get("stock_code") or raw.get("证券代码") or ""
        publish_date = raw.get("publish_date") or raw.get("发布日期") or ""
        return ({"title": str(title), "content": str(content),
                 "stock_code": str(stock_code), "publish_date": str(publish_date)},
                [], {"格式": "json"})

    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # 非 UTF-8 文件：多编码回退，并把乱码风险留给 REL/DOC 规则发现
        raw = p.read_bytes()
        text = None
        for enc in ("gb18030", "utf-16", "big5"):
            try:
                text = raw.decode(enc)
                print(f"[audit] ⚠ 输入非 UTF-8，已按 {enc} 解码: {path}", file=sys.stderr)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            text = raw.decode("utf-8", errors="replace")
    return ({"title": "", "content": text, "stock_code": "", "publish_date": ""},
            [], {"格式": suffix.lstrip(".") or "txt"})


# ---------------------------------------------------------------------------
# 模板查找（与 generate_docx.js 行为一致：文件名直查 + 扫描 template_id）
# ---------------------------------------------------------------------------

def find_template(template_id):
    if TEMPLATES_DIR.is_dir():
        candidate = TEMPLATES_DIR / (template_id + ".json")
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))
        scanned = 0
        for path in sorted(TEMPLATES_DIR.rglob("*.json")):
            if path.name.startswith("_"):
                continue
            scanned += 1
            try:
                tpl = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if isinstance(tpl, dict) and tpl.get("template_id") == template_id:
                return tpl
        raise SystemExit(
            f"[audit] ✗ 模板未找到: {template_id}（按文件名 + template_id 字段扫描了 {scanned} 个文件）")
    raise SystemExit(f"[audit] ✗ 模板目录不存在: {TEMPLATES_DIR}")


# ---------------------------------------------------------------------------
# 机构类型推断
# ---------------------------------------------------------------------------

def infer_institution(title, content, stock_code):
    text = (title + " " + content).lower()
    if any(w in text for w in ("香港联合交易所", "联交所", "h股", "港股")):
        return "overseas-listed"
    if stock_code or "股份有限公司" in title or "上市" in text:
        return "listed-company"
    if "保险" in text:
        return "insurance"
    if "银行" in text:
        return "bank"
    if "私募" in text and "基金" in text:
        return "fund-private"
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


# ---------------------------------------------------------------------------
# 规则配置加载
# ---------------------------------------------------------------------------

def load_rule_config(institution):
    rules = _load_json(RULES_PATH)
    sensitive = _load_json(SENSITIVE_PATH)

    base = rules.get("通用", {})
    switches = dict(base.get("规则开关", {}))
    entry = rules.get(institution) or {}
    switches.update(entry.get("覆盖", {}))
    for group in RULE_GROUPS:
        switches.setdefault(group, True)

    word_group = entry.get("禁用词组")
    words = []
    skipped = 0

    def _collect(items, group_name):
        nonlocal skipped
        for item in items or []:
            if not isinstance(item, dict) or not str(item.get("word") or "").strip():
                skipped += 1
                continue
            words.append({"word": str(item["word"]).strip(),
                          "basis": item.get("basis", ""), "group": group_name})

    _collect(sensitive.get("通用"), "通用")
    if word_group and word_group != "通用":
        _collect(sensitive.get(word_group), word_group)
    # 机构专属豁免：如港股公告必须使用『内幕消息』这一法定表述
    exempt = {str(w).strip() for w in (entry.get("豁免敏感词") or []) if str(w).strip()}
    if exempt:
        words = [w for w in words if w["word"] not in exempt]
    if skipped:
        RULE_LOAD_FAILURES.append(f"敏感词库有 {skipped} 条记录缺少 word 字段，已跳过")
    return switches, words


# ---------------------------------------------------------------------------
# 标题识别
# ---------------------------------------------------------------------------

def detect_title(doc, lines):
    if doc.get("title"):
        return doc["title"].strip()
    for line in lines:
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if m:
            return m.group(1)
    for line in lines:
        s = line.strip()
        if s:
            if len(s) <= 60 and not s.endswith(("。", "；", ";", "，", ",")):
                return s
            return ""
    return ""


def split_paragraphs(content):
    """按空行切分段落，返回 [(起始行号, 段落文本)]。"""
    paras = []
    buf, start = [], None
    for i, line in enumerate(content.splitlines(), 1):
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


# ---------------------------------------------------------------------------
# 规则组 1：完整性
# ---------------------------------------------------------------------------

PLACEHOLDER_RE = re.compile(r"\$\{[^}\s][^}]*\}")


def check_completeness(doc, lines, template, data):
    issues = []
    for i, line in enumerate(lines, 1):
        for m in PLACEHOLDER_RE.finditer(line):
            issues.append(make_issue(
                "COMP-001", SEV_ERROR, i,
                f"正文残留未替换的占位符 {m.group(0)}",
                suggestion="回到字段收集步骤补齐该字段后重新渲染",
                basis="公告定稿不得残留模板变量占位符", group=G_COMP))
    non_empty = [l for l in lines if l.strip()]
    if not non_empty:
        issues.append(make_issue(
            "COMP-002", SEV_ERROR, None,
            "公告内容为空，无法识别标题与正文",
            suggestion="检查输入文件是否完整",
            basis="公告必须具备标题与正文", group=G_COMP))
    elif not detect_title(doc, lines):
        issues.append(make_issue(
            "COMP-002", SEV_ERROR, None,
            "未识别到公告标题（无 # 标题行，首行也不像标题）",
            suggestion="在文首补充一级标题，如『# XX公司关于XX的公告』",
            basis="公告必须具备明确标题", group=G_COMP))
    tail = lines[-20:]
    has_sig_date = any(find_date(l) for l in tail) or any("日期" in l for l in tail)
    if non_empty and not has_sig_date:
        issues.append(make_issue(
            "COMP-003", SEV_WARN, None,
            "文末 20 行内未发现落款日期（XXXX年X月X日 样式）",
            suggestion="在落款处补充公告日期",
            basis="公告落款应注明发布日期", group=G_COMP))
    if template is not None and data is not None:
        for field in template.get("fields", []):
            if not isinstance(field, dict) or field.get("required") is not True:
                continue
            key = field.get("key", "")
            value = data.get(key)
            if key not in data or value is None or value == "" or value == [] or value == {}:
                label = field.get("label", key)
                state = "缺失" if key not in data else "为空"
                issues.append(make_issue(
                    "COMP-004", SEV_ERROR, None,
                    f"模板必填字段 {key}（{label}）在 data 中{state}",
                    suggestion=f"补充字段 {key} 后重新生成",
                    basis=f"模板 {template.get('template_id', '?')} 将 {key} 标记为 required=true",
                    group=G_COMP))
    return issues


# ---------------------------------------------------------------------------
# 规则组 2：逻辑
# ---------------------------------------------------------------------------

SHOULD_ATTEND_RE = re.compile(r"应出席[^\d]{0,12}(\d+)\s*[名个人员]")
ACTUAL_ATTEND_RE = re.compile(r"实际出席[^\d]{0,12}(\d+)\s*[名个人员]")
VOTE_RE = re.compile(r"赞成\s*(\d+)\s*票[^。；\n]{0,40}?反对\s*(\d+)\s*票[^。；\n]{0,40}?弃权\s*(\d+)\s*票")
VOTE_TOTAL_RE = re.compile(r"表决总?数?[:：]?\s*(\d+)\s*票")
PERCENT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
# 增长率/变动/阈值语境下 >100% 合法，用于 LOG-005 豁免
PCT_OVER_100_CONTEXT_RE = re.compile(
    r"增长|增幅|上升|提高|变动|同比|环比|涨幅|超额|超过|超出|"
    r"不低于|不高于|不少于|不超过|以上|以下|上限|下限|阈值|完成率|覆盖率")


def _data_get(data, *keys):
    if not data:
        return None
    for k in keys:
        v = data.get(k)
        if v not in (None, ""):
            return v
    return None


def _to_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def check_logic(doc, lines, data):
    issues = []
    full_text = "\n".join(lines)

    ann_date = find_date(str(_data_get(data, "announcement_date", "publish_date", "公告日期", "披露日期") or ""))
    meet_date = find_date(str(_data_get(data, "meeting_date", "会议日期", "召开日期") or ""))
    if ann_date is None:
        m = re.search(r"(?:公告日期|披露日期|发布日期)\s*[:：]?\s*([^\n，。；]{4,20})", full_text)
        if m:
            ann_date = find_date(m.group(1))
    if ann_date is None and doc.get("publish_date"):
        ann_date = find_date(doc["publish_date"])
    if meet_date is None:
        m = re.search(r"(?:会议日期|召开日期)\s*[:：]?\s*([^\n，。；]{4,20})", full_text)
        if m:
            meet_date = find_date(m.group(1))
    if meet_date is None:
        m = re.search(r"于\s*([^\n，。；]{4,24}?)\s*召开", full_text)
        if m:
            meet_date = find_date(m.group(1))
    if ann_date and meet_date and ann_date < meet_date:
        issues.append(make_issue(
            "LOG-001", SEV_ERROR, None,
            f"公告日期（{ann_date}）早于会议日期（{meet_date}）",
            suggestion="核对披露日期与会议召开日期，公告日期应不早于会议日期",
            basis="决议公告须于会议召开之后披露，日期先后矛盾属于重大逻辑错误", group=G_LOG))

    checked_attendance = False
    for i, line in enumerate(lines, 1):
        ms = SHOULD_ATTEND_RE.search(line)
        ma = ACTUAL_ATTEND_RE.search(line)
        if ms and ma:
            checked_attendance = True
            should, actual = int(ms.group(1)), int(ma.group(1))
            if should < actual:
                issues.append(make_issue(
                    "LOG-002", SEV_ERROR, i,
                    f"应出席 {should} 人小于实际出席 {actual} 人",
                    suggestion="核对出席人数表述，实际出席不应超过应出席",
                    basis="出席人数逻辑关系：实际出席 ≤ 应出席", group=G_LOG))
    if not checked_attendance:
        should = _to_int(_data_get(data, "should_attend", "应出席人数"))
        actual = _to_int(_data_get(data, "actual_attend", "实际出席人数"))
        if should is not None and actual is not None and should < actual:
            issues.append(make_issue(
                "LOG-002", SEV_ERROR, None,
                f"data 中应出席 {should} 人小于实际出席 {actual} 人",
                suggestion="核对出席人数字段",
                basis="出席人数逻辑关系：实际出席 ≤ 应出席", group=G_LOG))

    doc_actual = None
    m = ACTUAL_ATTEND_RE.search(full_text)
    if m:
        doc_actual = int(m.group(1))
    elif SHOULD_ATTEND_RE.search(full_text):
        doc_actual = int(SHOULD_ATTEND_RE.search(full_text).group(1))
    if doc_actual is None:
        doc_actual = _to_int(_data_get(data, "actual_attend", "should_attend"))
    for i, line in enumerate(lines, 1):
        vm = VOTE_RE.search(line)
        if not vm:
            continue
        agree, against, abstain = int(vm.group(1)), int(vm.group(2)), int(vm.group(3))
        total = agree + against + abstain
        ref = None
        tm = VOTE_TOTAL_RE.search(line)
        if tm:
            ref = int(tm.group(1))
        elif doc_actual is not None:
            ref = doc_actual
        if ref is not None and total != ref:
            issues.append(make_issue(
                "LOG-003", SEV_ERROR, i,
                f"表决票数不平：赞成 {agree} + 反对 {against} + 弃权 {abstain} = {total}，"
                f"与表决基数 {ref} 不一致",
                suggestion="核对各项票数与有表决权的出席人数",
                basis="表决结果各项票数之和应等于参与表决的总票数/出席人数", group=G_LOG))

    rp = re.search(r"报告期(?:末|截止日?|截至)?\s*[:：]?\s*([^\n，。；]{4,24})", full_text)
    if rp:
        rp_date = find_date(rp.group(1))
        ref_date = ann_date
        if ref_date is None:
            tail_dates = [find_date(l) for l in lines[-20:]]
            tail_dates = [d for d in tail_dates if d]
            ref_date = tail_dates[-1] if tail_dates else None
        if rp_date and ref_date and rp_date > ref_date:
            issues.append(make_issue(
                "LOG-004", SEV_WARN, None,
                f"报告期（{rp_date}）晚于公告日期（{ref_date}）",
                suggestion="核对报告期与披露日期",
                basis="定期报告的报告期截止日应早于公告披露日期", group=G_LOG))

    for i, line in enumerate(lines, 1):
        for m in PERCENT_RE.finditer(line):
            v = float(m.group(1))
            if v > 100 or v < 0:
                # 增长率/变动幅度/阈值类指标的百分比本就可以越过 100%，
                # 只有持股、表决权这类占比才受 0-100 约束。
                if PCT_OVER_100_CONTEXT_RE.search(line):
                    continue
                issues.append(make_issue(
                    "LOG-005", SEV_WARN, i,
                    f"百分比数值越界：{m.group(1)}%（超出 0-100 区间）",
                    suggestion="核对比例数值，若为增长率等可超过 100% 的指标请确认口径",
                    basis="持股比例、表决权比例等常规百分比应在 0-100% 之间", group=G_LOG))
    return issues


def _normalize_number(num_str, unit_str=""):
    """归一化数字串 + 单位到统一基准（元 / 股）。

    去除千分位逗号与空格；按单位换算：万元→×1e4、亿元→×1e8、
    万股/万份→×1e4、亿股→×1e8。无法解析返回 None。
    """
    s = re.sub(r"[,\s]", "", str(num_str))
    try:
        val = float(s)
    except (TypeError, ValueError):
        return None
    u = (unit_str or "").strip()
    if u == "万元" or u == "万份":
        val *= 1e4
    elif u == "亿元":
        val *= 1e8
    elif u == "万股":
        val *= 1e4
    elif u == "亿股":
        val *= 1e8
    return round(val, 6)


def check_logic_balance(lines, cfg):
    """LOG-006 数据勾稽一致性：同一指标在正文多处出现但数值不一致。

    配置见 rules/logic-balance.json，规则驱动（加指标不改代码）。
    同一指标提取到 >= min_occurrences 个数值且存在不同值时报警；数值相同
    的重复表述（如 5,000万元 与 5000万元）不报。

    pattern 可用命名组：`num`（数值，缺省取第 1 个捕获组）、`unit`（单位，
    缺省取第 2 个捕获组或指标 unit）、`subject`（持有主体）。指标声明
    `by_subject: true` 时按主体分组比较——"A公司持股比例60%、B公司40%"
    属正常披露，不能当成同一指标的矛盾。
    """
    if not cfg:
        return []
    spec = cfg.get("LOG-006") or {}
    indicators = spec.get("indicators") or []
    if not indicators:
        return []
    sev = spec.get("severity", SEV_ERROR)
    if sev not in SEVERITIES:
        sev = SEV_ERROR
    try:
        min_occ = max(2, int(spec.get("min_occurrences", 2) or 2))
    except (TypeError, ValueError):
        min_occ = 2
    issues = []
    for ind in indicators:
        if not isinstance(ind, dict):
            continue
        name = ind.get("name", "")
        try:
            rx = re.compile(ind["pattern"])
        except re.error as e:
            print(f"[audit] ⚠ LOG-006 指标『{name}』正则无效已跳过: {e}", file=sys.stderr)
            continue
        fallback_unit = ind.get("unit", "")
        by_subject = bool(ind.get("by_subject"))
        samples = []    # [(主体, 归一化数值, 行号, 匹配原文)]
        for i, line in enumerate(lines, 1):
            for m in rx.finditer(line):
                gd = m.groupdict()
                positional = [g for g in m.groups() if g]
                raw = gd.get("num")
                if raw is None:
                    if not positional:
                        continue
                    raw = positional[0]
                    unit = positional[1] if len(positional) > 1 else fallback_unit
                else:
                    unit = gd.get("unit") or fallback_unit
                v = _normalize_number(raw, unit)
                if v is None:
                    continue
                subject = (gd.get("subject") or "").strip() if by_subject else ""
                samples.append((subject, v, i, m.group(0)))
        if by_subject:
            buckets = {}
            for s in samples:
                buckets.setdefault(s[0], []).append(s)
        else:
            buckets = {"": samples}
        # 无主体的匹配归入最后一桶，消息里标注"未标明主体"，避免与具名主体混比
        for subject in sorted(buckets, key=lambda k: (k != "", k)):
            samps = buckets[subject]
            if len(samps) < min_occ or len({s[1] for s in samps}) < 2:
                continue
            scope = f"（主体：{subject}）" if subject else ""
            detail = "；".join(f"『{raw[:30]}』(第{ln}行)" for _, _, ln, raw in samps)
            issues.append(make_issue(
                "LOG-006", sev, samps[0][2],
                f"指标『{name}』在正文多处数值不一致{scope}：{detail}",
                suggestion=spec.get("suggestion", ""),
                basis=spec.get("basis", ""), group=G_LOG,
                context=f"主体：{subject or '未标明'}｜取值："
                        + "、".join(str(s[1]) for s in samps)))
    return issues


# ---------------------------------------------------------------------------
# 规则组 3：日期一致性（落款日期 vs 正文日期）
# ---------------------------------------------------------------------------

# 落款行排除词：这些行里的日期是事件日期/正文明示日期而非落款日期
SIGN_EXCLUDE_WORDS = (
    "会议", "召开", "举行", "签署", "签订", "截至", "截止", "报告期", "生效",
    "成立", "设立", "收到", "出具", "有效期", "期间", "起至", "至今", "自",
    "审议", "决议", "通过", "披露", "发行", "上市", "交割", "完成",
    # 正文明示的公告/披露/签署日期不是落款（避免 DATE-003 误报）
    "公告日期", "披露日期", "发布日期", "签署日期", "公告日",
    # 通知类公告正文里的登记日/除权日/缴款日等都在文末 SIGN_TAIL_LINES 行内，
    # 一旦被当成落款会连带 DATE-003（多个落款）和 DATE-007 一起误报。
    "登记日", "股权登记", "除权", "除息", "缴款", "兑付", "赎回", "到期日",
    "定于", "将于", "拟于", "届时", "时间",
)
# 事件动词：含这些词的行中的日期视作事件日期
EVENT_VERBS = (
    "召开", "举行", "作出", "做出", "签署", "签订", "审议通过", "决议", "表决通过",
    "收到", "出具", "完成", "生效", "成立", "挂牌", "交割", "过户", "缴纳",
)
PERIOD_RE = re.compile(r"自\s*([^\n，。；]{4,24}?)\s*(?:起)?\s*至\s*([^\n，。；]{4,24}?)\s*(?:止|$|[，。；])")
EXPLICIT_ANN_DATE_RE = re.compile(r"(?:公告日期|披露日期|发布日期|签署日期)\s*[:：]\s*([^\n，。；]{4,24})")
# 前瞻性日期（尚未发生）不能参与"落款不得晚于事件"的时间线判定：
# "公司拟于2026年11月5日召开股东大会" 的会议日期晚于落款属正常披露。
# 只列明确的前瞻措辞，不用裸"拟"——"提名委员会"这类词会把已发生事件误判成未来。
FUTURE_MARK_RE = re.compile(
    r"将于|拟于|定于|计划于|预计于|届时|安排在|尚未|"
    r"拟(?:召开|举行|审议|披露|选举|提名)|(?:计划|预计)[^\n]{0,8}(?:召开|举行|披露|完成|生效)"
)


def detect_signature_dates(lines):
    """识别落款日期。

    落款日期的判定：位于文末 SIGN_TAIL_LINES 行内，且该行去掉日期后剩余
    内容很短（独立成行的日期，或"XX公司 二〇二六年七月三十日"这类落款），
    且不含事件动词（避免把"于X日召开会议"误判为落款）。
    """
    if not lines:
        return []
    tail_start = max(0, len(lines) - SIGN_TAIL_LINES)
    out = []
    for offset, line in enumerate(lines[tail_start:]):
        s = line.strip()
        if not s:
            continue
        if any(w in s for w in SIGN_EXCLUDE_WORDS):
            continue
        for d in tq.find_all_dates(s):
            residue = s.replace(d["raw"], "").strip()
            residue = re.sub(r"^[#*\->\s]+|[。，；：\s]+$", "", residue)
            # 独立成行的日期，或仅跟少量落款主体文字
            if len(residue) <= 14:
                # 注意：**d 必须在前，"line" 在后——d 自带的 line 是片段内行号（恒为 1），
                # 放在后面会覆盖掉这里算出的文档行号
                out.append({**d, "line": tail_start + offset + 1})
    return out


def detect_event_dates(lines):
    """识别正文中的事件日期（含事件动词的行中的日期）。

    注意：in_tail 按"最后 SIGN_TAIL_LINES 行"粗判，短公告会把整篇正文都算进
    落款区；DATE-001 已改为按落款日期行号过滤，不再依赖该字段。
    """
    tail_start = max(0, len(lines) - SIGN_TAIL_LINES)
    out = []
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if not any(v in line for v in EVENT_VERBS):
            continue
        if FUTURE_MARK_RE.search(line):
            continue
        for d in tq.find_all_dates(line):
            if d["valid"] and d["date"]:
                # **d 在前，避免片段内行号覆盖文档行号（同 detect_signature_dates）
                out.append({**d, "line": i, "in_tail": (i - 1) >= tail_start})
    return out


def check_dates(doc, lines, data, input_path=None):
    issues = []
    full_text = "\n".join(lines)
    all_dates = tq.find_all_dates(full_text)

    # ---- DATE-004 无效日期 ----
    for d in all_dates:
        if not d["valid"]:
            issues.append(make_issue(
                "DATE-004", SEV_ERROR, d["line"],
                f"日期无效：『{d['raw']}』（该年月不存在此日）",
                suggestion="核对并修正为真实存在的日期",
                basis="公告中的日期必须是真实有效的日历日期", group=G_DATE))

    sig_dates = [d for d in detect_signature_dates(lines) if d["valid"] and d["date"]]
    sig_set = sorted({d["date"] for d in sig_dates})

    # ---- DATE-003 多个互不相同的落款日期 ----
    if len(sig_set) > 1:
        issues.append(make_issue(
            "DATE-003", SEV_ERROR, sig_dates[0]["line"],
            "文末存在多个互不相同的落款日期：" + "、".join(str(x) for x in sig_set),
            suggestion="统一落款日期；若确为董事会/监事会分别落款，请确认各自日期无误",
            basis="同一份公告的落款日期应唯一，多个矛盾落款属于形式错误", group=G_DATE))

    sig_date = sig_set[-1] if sig_set else None

    if sig_date:
        # ---- DATE-001 落款早于正文事件日 ----
        # 事件日期在落款之前叙述：事件行号 < 第一个落款日期行号 才是正文事件。
        # 不用 detect_event_dates 的 in_tail 标志——它按"最后 SIGN_TAIL_LINES 行"
        # 判定，短公告（≤15 行）会把整篇正文都算进落款区，导致 DATE-001 漏报。
        sig_line = min(d["line"] for d in sig_dates)
        events = [e for e in detect_event_dates(lines) if e["line"] < sig_line]
        later = [e for e in events if e["date"] and e["date"] > sig_date]
        if later:
            worst = max(later, key=lambda e: e["date"])
            issues.append(make_issue(
                "DATE-001", SEV_ERROR, worst["line"],
                f"落款日期（{sig_date}）早于正文中的事件日期（{worst['date']}，"
                f"见第 {worst['line']} 行『{worst['raw']}』）",
                suggestion="公告落款日期不得早于其所述已发生事项的日期，请核对两者",
                basis="公告须于所述事项发生之后签发，落款早于事件日期属于重大逻辑矛盾",
                group=G_DATE))

        # ---- DATE-002 落款 ≠ 正文明示的公告日期 ----
        for m in EXPLICIT_ANN_DATE_RE.finditer(full_text):
            stated = find_date(m.group(1))
            if stated and stated != sig_date:
                issues.append(make_issue(
                    "DATE-002", SEV_ERROR, full_text.count("\n", 0, m.start()) + 1,
                    f"正文声明的公告日期（{stated}）与文末落款日期（{sig_date}）不一致",
                    suggestion="统一正文声明日期与落款日期",
                    basis="同一公告内声明的披露日期与落款日期必须一致", group=G_DATE))
                break

        # ---- DATE-006 落款 vs data 字段 ----
        data_date = find_date(str(_data_get(
            data, "announcement_date", "publish_date", "公告日期", "披露日期") or ""))
        if data_date and data_date != sig_date:
            issues.append(make_issue(
                "DATE-006", SEV_WARN, None,
                f"落款日期（{sig_date}）与 data 中的公告日期（{data_date}）不一致",
                suggestion="核对 data 字段与正文落款，以实际签发日期为准",
                basis="生成公告所用字段应与正文落款保持一致", group=G_DATE))

        # ---- DATE-007 未来日期 ----
        today = date.today()
        if sig_date > today:
            issues.append(make_issue(
                "DATE-007", SEV_WARN, None,
                f"落款日期（{sig_date}）晚于当前日期（{today}）",
                suggestion="确认是否为预先拟稿；正式发布前应改为实际签发日期",
                basis="公告落款日期通常不应晚于实际发布日期", group=G_DATE))

        # ---- DATE-008 落款 vs 文件名日期 ----
        if input_path:
            fname_date = find_date(Path(input_path).stem)
            if fname_date and fname_date != sig_date:
                issues.append(make_issue(
                    "DATE-008", SEV_WARN, None,
                    f"落款日期（{sig_date}）与文件名中的日期（{fname_date}）不一致",
                    suggestion="核对文件命名与正文落款日期",
                    basis="文件名日期宜与公告落款日期保持一致，便于归档检索", group=G_DATE))

    # ---- DATE-005 期间起止倒置 ----
    for m in PERIOD_RE.finditer(full_text):
        d1, d2 = find_date(m.group(1)), find_date(m.group(2))
        if d1 and d2 and d1 > d2:
            issues.append(make_issue(
                "DATE-005", SEV_ERROR, full_text.count("\n", 0, m.start()) + 1,
                f"期间起止倒置：起始 {d1} 晚于截止 {d2}（『{m.group(0)[:40]}』）",
                suggestion="核对并交换起止日期",
                basis="期间的起始日期必须早于或等于截止日期", group=G_DATE))

    # ---- DATE-009 日期格式混用 ----
    # 仅统计正文（不含落款区）：正文用阿拉伯数字、落款用中文数字是公文规范做法，
    # 若把落款一并统计会对几乎所有规范公告误报。
    sig_lines = {d["line"] for d in sig_dates}
    body_styles = {d["style"] for d in all_dates
                   if d["valid"] and d["line"] not in sig_lines}
    if len(body_styles) > 1:
        label = {"cn": "中文数字（二〇二六年七月三十日）",
                 "cjk_arabic": "阿拉伯数字年月日（2026年7月30日）",
                 "iso": "连字符（2026-07-30）"}
        issues.append(make_issue(
            "DATE-009", SEV_INFO, None,
            "正文日期格式混用：" + "、".join(label.get(s, s) for s in sorted(body_styles)),
            suggestion="统一正文日期格式（落款用中文数字属规范做法，不在此列）",
            basis="同一文书正文内日期表达格式宜保持统一", group=G_DATE))

    return issues


# ---------------------------------------------------------------------------
# 规则组 4：措辞
# ---------------------------------------------------------------------------

CJK = r"一-鿿"
HALF_PUNCT_BETWEEN_CJK_RE = re.compile(rf"[{CJK}]\s*([,;:!?])\s*[{CJK}]")
REPEAT_PUNCT_RE = re.compile(r"([。，；！？、])\1+")
HALF_PAREN_CJK_RE = re.compile(rf"\([^()]*[{CJK}][^()]*\)")
PAIRS = (("（", "）"), ("【", "】"), ("《", "》"), ("“", "”"), ("‘", "’"), ("「", "」"))


def check_wording(doc, lines, title):
    cfg = _load_json(WORDING_PATH, {})
    if not cfg:
        return []
    issues = []
    full_text = "\n".join(lines)

    # ---- WORD-001/002/003/004/006：词条匹配型 ----
    for rule_id in ("WORD-001", "WORD-002", "WORD-003", "WORD-004", "WORD-006"):
        spec = cfg.get(rule_id)
        if not isinstance(spec, dict):
            continue
        spec_sev = spec.get("severity", SEV_WARN)
        for i, line in enumerate(lines, 1):
            for item in spec.get("items", []):
                if not isinstance(item, dict):
                    continue
                word = item.get("word", "")
                if not word or word not in line:
                    continue
                # 词条可自带 severity：整组是"错误"级时，风格类词条（其它/订于）
                # 不该把文档判成不通过，用词条级覆盖把硬性错误与软性建议分开。
                sev = item.get("severity")
                if sev not in SEVERITIES:
                    sev = spec_sev
                fix = item.get("fix", "")
                note = item.get("note", "")
                fix_txt = f"，建议改为『{fix}』" if fix and fix != "删除" else (
                    "，建议删除" if fix == "删除" else "")
                issues.append(make_issue(
                    rule_id, sev, i,
                    f"{spec.get('name', rule_id)}：出现『{word}』{fix_txt}"
                    + (f"（{note}）" if note else ""),
                    suggestion=spec.get("suggestion", ""),
                    basis=spec.get("basis", ""), group=G_WORD))

    # ---- WORD-005 标点 ----
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("|") or line.strip().startswith("```"):
            continue    # 表格行与代码块跳过
        for m in HALF_PUNCT_BETWEEN_CJK_RE.finditer(line):
            issues.append(make_issue(
                "WORD-005", SEV_WARN, i,
                f"中文之间使用半角标点『{m.group(1)}』（应为全角）",
                suggestion="中文语境统一使用全角标点（，。；：！？）",
                basis="《标点符号用法》：中文文本应使用全角标点", group=G_WORD))
        for m in REPEAT_PUNCT_RE.finditer(line):
            issues.append(make_issue(
                "WORD-005", SEV_WARN, i,
                f"连续重复标点『{m.group(0)}』",
                suggestion="删除多余标点",
                basis="标点符号不应连续重复使用", group=G_WORD))
        for m in HALF_PAREN_CJK_RE.finditer(line):
            issues.append(make_issue(
                "WORD-005", SEV_INFO, i,
                f"中文内容使用半角括号：『{m.group(0)[:30]}』",
                suggestion="中文语境使用全角括号（）",
                basis="中文排版规范：中文内容宜用全角括号", group=G_WORD))
    for lo, hi in PAIRS:
        n1, n2 = full_text.count(lo), full_text.count(hi)
        if n1 != n2:
            issues.append(make_issue(
                "WORD-005", SEV_WARN, None,
                f"成对标点不配对：『{lo}』{n1} 个 / 『{hi}』{n2} 个",
                suggestion="检查并补全缺失的配对标点",
                basis="成对标点必须成对出现", group=G_WORD))

    # ---- WORD-007 公文结束语 ----
    spec7 = cfg.get("WORD-007") or {}
    endings = spec7.get("endings", [])
    if endings and full_text.strip() and not any(e in full_text for e in endings):
        issues.append(make_issue(
            "WORD-007", spec7.get("severity", SEV_INFO), None,
            "正文未见规范结束语（" + "/".join(endings[:3]) + " 等）",
            suggestion=spec7.get("suggestion", ""),
            basis=spec7.get("basis", ""), group=G_WORD))

    # ---- WORD-008 主体称谓不一致 ----
    spec8 = cfg.get("WORD-008") or {}
    for group_aliases in spec8.get("alias_groups", []):
        counts = {a: full_text.count(a) for a in group_aliases}
        present = {a: c for a, c in counts.items() if c > 0}
        total = sum(present.values())
        if (len(present) >= spec8.get("min_variants", 2)
                and total >= spec8.get("min_total_hits", 4)):
            detail = "、".join(f"{a}×{c}" for a, c in
                              sorted(present.items(), key=lambda kv: -kv[1]))
            issues.append(make_issue(
                "WORD-008", spec8.get("severity", SEV_WARN), None,
                f"同一主体存在多种称谓：{detail}",
                suggestion=spec8.get("suggestion", ""),
                basis=spec8.get("basis", ""), group=G_WORD, semantic=True))

    # ---- WORD-009 数字用法不统一 ----
    spec9 = cfg.get("WORD-009") or {}
    cn_chars = tq.CN_NUM_CHARS
    for unit in spec9.get("check_units", []):
        arabic = len(re.findall(rf"\d\s*{re.escape(unit)}", full_text))
        chinese = len(re.findall(rf"[{re.escape(cn_chars)}]\s*{re.escape(unit)}", full_text))
        if arabic and chinese:
            issues.append(make_issue(
                "WORD-009", spec9.get("severity", SEV_INFO), None,
                f"『{unit}』的数字用法不统一：阿拉伯数字 {arabic} 处 / 中文数字 {chinese} 处",
                suggestion=spec9.get("suggestion", ""),
                basis=spec9.get("basis", ""), group=G_WORD))

    # ---- WORD-010 空格问题 ----
    # 披露头（证券代码/简称/公告编号一行）与表格行按规范用空格分栏，不算异常
    spec10 = cfg.get("WORD-010") or {}
    header_kw = ("证券代码", "证券简称", "公告编号", "股票代码", "股票简称",
                 "基金代码", "基金简称", "基金名称", "公司简称", "债券简称",
                 "债券代码", "发行人简称", "统一社会信用代码", "产品编码",
                 "报告期", "管理人", "管理机构", "上市地点")

    def _skip_space_check(line):
        s = line.strip()
        if s.startswith("#"):
            return True      # Markdown 标题不是正文句子
        if s.startswith("|") or s.startswith("```"):
            return True
        if "：" in s and sum(1 for k in header_kw if k in s) >= 2:
            return True      # 披露头分栏（证券代码／简称／编号等用空格对齐）
        if re.search(r"\S {3,}\S", s):
            return True      # 连续 3 空格以上为对齐分栏，非误插空格
        return False

    for pat in spec10.get("patterns", []):
        try:
            rx = re.compile(pat.get("regex", ""))
        except re.error as e:
            print(f"[audit] ⚠ WORD-010 正则无效已跳过: {pat.get('regex')} ({e})", file=sys.stderr)
            continue
        for i, line in enumerate(lines, 1):
            if _skip_space_check(line):
                continue
            if rx.search(line):
                issues.append(make_issue(
                    "WORD-010", spec10.get("severity", SEV_WARN), i,
                    f"{pat.get('desc', '空白字符异常')}",
                    suggestion=spec10.get("suggestion", ""),
                    basis=spec10.get("basis", ""), group=G_WORD))
                break   # 同一规则每种模式只报首处，避免刷屏
    return issues


# ---------------------------------------------------------------------------
# 规则组 5：相关性 / 无关内容
# ---------------------------------------------------------------------------

ORG_NAME_RE = re.compile(
    rf"[{CJK}][{CJK}（）()]{{1,20}}?"
    r"(?:股份有限公司|有限责任公司|有限公司|集团有限公司|集团|银行股份有限公司|银行|"
    r"证券股份有限公司|证券|基金管理有限公司|保险股份有限公司|信托有限公司|"
    r"人民政府|管理委员会|人民法院)")
# 串稿判定只认带完整企业形态后缀的机构全称：『XX银行/XX证券/XX集团』
# 在正文里常是业务对手或产品名，按全称报会产生大量误报。
STRONG_ORG_RE = re.compile(
    rf"[{CJK}][{CJK}（）()]{{1,30}}?"
    r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|"
    r"银行股份有限公司|证券股份有限公司|基金管理有限公司|保险股份有限公司|信托有限公司|"
    r"人民政府|管理委员会|人民法院)")
RELATION_WORDS = (
    "子公司", "全资", "控股", "参股", "关联方", "关联交易", "交易对方", "受让方",
    "转让方", "合作", "收购", "被收购", "供应商", "客户", "合并", "被投资",
    "承销商", "保荐", "会计师事务所", "律师事务所", "评估机构", "托管", "签署",
    "对方", "标的", "投资方", "发行人", "主承销",
)
# 机构名抓取会把前置动词一起吃进去（『决定投资建设XX公司』），比对前先剥掉
_ORG_PREFIX_NOISE_RE = re.compile(
    r"^(?:关于|决定|投资|建设|运营的|运营|所使用的|使用|经|在|由|对|向|与|和|"
    r"及|等|将|拟|已|于|为|本|该|被|从|委托|通过|指定|并)+")
# 监管机构/登记结算/司法机构出现在正文属正常披露，不算串稿
REL_ORG_WHITELIST = (
    "监督管理委员会", "证券交易所", "登记结算", "清算所", "人民法院",
    "仲裁委员会", "会计师事务所", "律师事务所", "评估机构", "保荐机构",
    "中国人民银行", "财政部", "国务院",
)


def _clean_org(name: str) -> str:
    """剥掉机构名前面的动词/介词，保留可作为主体比对的名称。"""
    cleaned = name
    while True:
        m = _ORG_PREFIX_NOISE_RE.match(cleaned)
        if not m:
            return cleaned
        rest = cleaned[m.end():]
        if len(rest) < 4:
            return cleaned
        cleaned = rest


def _compile_patterns(pats, tag):
    out = []
    for p in pats:
        try:
            out.append((p, re.compile(p)))
        except re.error as e:
            print(f"[audit] ⚠ {tag} 正则无效已跳过: {p} ({e})", file=sys.stderr)
    return out


def check_relevance(doc, lines, title, data):
    cfg = _load_json(IRRELEVANCE_PATH, {})
    if not cfg:
        return []
    issues = []
    full_text = "\n".join(lines)
    whitelist = cfg.get("boilerplate_whitelist", [])

    def is_boilerplate(text):
        return any(w in text for w in whitelist)

    # ---- REL-001 / REL-002 / REL-003 模式匹配型 ----
    for rule_id in ("REL-001", "REL-002", "REL-003"):
        spec = cfg.get(rule_id)
        if not isinstance(spec, dict):
            continue
        sev = spec.get("severity", SEV_WARN)
        compiled = _compile_patterns(spec.get("patterns", []), rule_id)
        seen = set()
        for i, line in enumerate(lines, 1):
            # 生成器用 <div align='right'> 给落款做对齐，属于排版而非网页残渣；
            # 仅在已含 align 属性的行上剥掉 div 标签，其他 div 仍按爬取残渣报。
            scan_line = line
            if rule_id == "REL-003" and re.search(r"<div\s+align=", line):
                scan_line = re.sub(r"</?div\b[^>]*>", "", line)
            # 先收集本行全部命中，再按跨度去重：同一处文字被多个模式（如
            # 『请在此处填写』与『此处填写』）命中时只保留最长的那条
            hits = []
            for raw, rx in compiled:
                m = rx.search(scan_line)
                if m:
                    hits.append((m.start(), m.end(), raw, m.group(0)))
            hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
            kept = []
            for start, end, raw, txt in hits:
                if any(start < ke and end > ks for ks, ke in kept):
                    continue      # 与已保留的命中重叠
                kept.append((start, end))
                key = (rule_id, raw)
                if key in seen:
                    continue      # 同一模式全文只报首处
                seen.add(key)
                issues.append(make_issue(
                    rule_id, sev, i,
                    f"{spec.get('name', rule_id)}：命中『{txt[:40]}』",
                    suggestion=spec.get("suggestion", ""),
                    basis=spec.get("basis", ""), group=G_REL))

    paras = split_paragraphs(full_text)

    # ---- REL-004 串稿（正文出现与标题主体不同的机构全称）----
    title_orgs = {_clean_org(o) for o in STRONG_ORG_RE.findall(title or "")}
    # 等长机构名在 set 上 max() 的胜出者随进程哈希变化，主主体一换整条 REL-004
    # 结论就变。排序后再取，保证同输入同输出。
    main_org = _clean_org(max(sorted(title_orgs), key=len)) if title_orgs else ""
    if main_org:
        reported = set()
        for ln, para in paras:
            if is_boilerplate(para):
                continue
            for org in STRONG_ORG_RE.findall(para):
                org = _clean_org(org)
                if org == main_org or org in main_org or main_org in org:
                    continue
                if any(w in org for w in REL_ORG_WHITELIST):
                    continue
                if len(org) < 4 or org in reported:
                    continue
                if any(w in para for w in RELATION_WORDS):
                    continue      # 关联方/交易对手等正当提及
                reported.add(org)
                issues.append(make_issue(
                    "REL-004", SEV_WARN, ln,
                    f"正文出现与标题主体（{main_org}）不同的机构名称『{org}』，"
                    f"且上下文未见关联关系说明，疑似串稿",
                    suggestion="确认该主体是否属于本公告事项；若为误粘贴请删除",
                    basis="公告正文不应出现与本次事项无关的其他机构",
                    group=G_REL, semantic=True))

    # ---- REL-005 段落离题 ----
    spec5 = cfg.get("REL-005") or {}
    min_chars = spec5.get("min_paragraph_chars", 30)
    terms = _extract_topic_terms(title, data, full_text, spec5)
    if terms:
        for ln, para in paras:
            body = re.sub(r"[^一-鿿]", "", para)
            if len(body) < min_chars or is_boilerplate(para):
                continue
            if not any(t in para for t in terms):
                issues.append(make_issue(
                    "REL-005", spec5.get("severity", SEV_WARN), ln,
                    f"该段与公告主题无共同关键词，疑似无关内容："
                    f"『{para[:50]}{'…' if len(para) > 50 else ''}』",
                    suggestion=spec5.get("suggestion", ""),
                    basis=spec5.get("basis", ""), group=G_REL, semantic=True))

    # ---- REL-006 重复段落 ----
    spec6 = cfg.get("REL-006") or {}
    min6 = spec6.get("min_paragraph_chars", 40)
    seen_para = {}
    for ln, para in paras:
        norm = re.sub(r"\s", "", para)
        if len(norm) < min6 or is_boilerplate(para):
            continue
        if norm in seen_para:
            first = seen_para[norm]
            if ln - first > 1:
                issues.append(make_issue(
                    "REL-006", spec6.get("severity", SEV_WARN), ln,
                    f"该段与第 {first} 行段落完全重复："
                    f"『{para[:40]}{'…' if len(para) > 40 else ''}』",
                    suggestion=spec6.get("suggestion", ""),
                    basis=spec6.get("basis", ""), group=G_REL))
        else:
            seen_para[norm] = ln

    # ---- REL-007 疑似他文标题混入 ----
    spec7 = cfg.get("REL-007") or {}
    tp = spec7.get("title_pattern")
    if tp:
        try:
            rx = re.compile(tp)
            norm_title = re.sub(r"[\s#]", "", title or "")
            for i, line in enumerate(lines, 1):
                if i <= 3:
                    continue      # 前 3 行是正标题区
                s = line.strip()
                if not s or not rx.match(s):
                    continue
                if re.sub(r"[\s#]", "", s) == norm_title:
                    continue
                issues.append(make_issue(
                    "REL-007", spec7.get("severity", SEV_INFO), i,
                    f"正文中部出现完整公告标题『{s[:50]}』，与主标题不同",
                    suggestion=spec7.get("suggestion", ""),
                    basis=spec7.get("basis", ""), group=G_REL, semantic=True))
        except re.error as e:
            print(f"[audit] ⚠ REL-007 正则无效已跳过: {e}", file=sys.stderr)

    return issues


def _extract_topic_terms(title, data, full_text, cfg):
    """抽取公告主题词：标题 n-gram ∪ data 值 n-gram ∪ 全文高频 2-gram。"""
    stop = set(cfg.get("stopwords", []))
    sizes = cfg.get("topic_ngram_size", [2, 3])
    terms = set()

    def add_ngrams(text):
        t = re.sub(r"[^一-鿿]", "", text or "")
        for n in sizes:
            for i in range(len(t) - n + 1):
                g = t[i:i + n]
                if g not in stop:
                    terms.add(g)

    add_ngrams(title)
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, str) and len(v) <= 100:
                add_ngrams(v)

    body = re.sub(r"[^一-鿿]", "", full_text)
    freq = {}
    for i in range(len(body) - 1):
        g = body[i:i + 2]
        if g in stop:
            continue
        freq[g] = freq.get(g, 0) + 1
    top = sorted(freq.items(), key=lambda kv: -kv[1])[:cfg.get("top_frequent_ngrams", 25)]
    for g, _ in top:
        terms.add(g)
    return terms


# ---------------------------------------------------------------------------
# 规则组 6：格式
# ---------------------------------------------------------------------------

STOCK_CODE_RE = re.compile(r"证券代码\s*[:：]\s*([A-Za-z0-9]+)")
ANN_NO_RE = re.compile(r"公告编号\s*[:：]\s*(\S+)")
# 正式文件标题的常见收尾词：公告/报告之外还有预告、说明书、简章等
TITLE_KIND_WORDS = (
    "公告", "报告", "声明", "通知", "预告", "说明书", "简章", "公示",
    "决定", "决议", "文件", "办法", "规定", "规则", "意见", "函", "方案", "协议", "合同",
)
ANN_NO_VALID_RE = re.compile(r"^(临\s*)?\d{4}\s*[-—－]\s*\d+号?$")
TABLE_SEP_RE = re.compile(r"^\|[\s\-:|]+\|$")


def check_format(doc, lines, title_text):
    issues = []
    code_value = doc.get("stock_code") or ""
    code_line = None
    if not code_value:
        for i, line in enumerate(lines, 1):
            m = STOCK_CODE_RE.search(line)
            if m:
                code_value, code_line = m.group(1), i
                break
    if code_value:
        v = code_value.strip()
        if v.isdigit() and len(v) not in (5, 6):
            issues.append(make_issue(
                "FMT-001", SEV_WARN, code_line,
                f"证券代码『{v}』为纯数字但长度为 {len(v)} 位，非 A 股 6 位规范",
                suggestion="核对证券代码位数；如为港股 5 位代码请忽略本条",
                basis="A 股证券代码为 6 位数字", group=G_FMT))

    for i, line in enumerate(lines, 1):
        m = ANN_NO_RE.search(line)
        if m:
            no = m.group(1).strip().rstrip("。；;，,")
            if not ANN_NO_VALID_RE.match(no):
                issues.append(make_issue(
                    "FMT-002", SEV_INFO, i,
                    f"公告编号『{no}』不符合常见格式（如 2026-015 / 临2026-015）",
                    suggestion="按『年份-序号』或『临年份-序号』格式核对公告编号",
                    basis="交易所公告编号通行格式为 XXXX-XXX 或 临XXXX-XXX", group=G_FMT))
            break

    if title_text and not any(w in title_text for w in TITLE_KIND_WORDS):
        issues.append(make_issue(
            "FMT-003", SEV_WARN, None,
            f"标题『{title_text[:40]}』不含常见的文件类型词（公告/报告/通知等）",
            suggestion="确认标题是否符合公告命名习惯",
            basis="正式文件标题通常以文件类型词收尾", group=G_FMT))

    block = []

    def flush_block():
        if len(block) < 2:
            return
        counts = []
        for ln, text in block:
            if TABLE_SEP_RE.match(text):
                continue
            cells = text.strip().strip("|").split("|")
            counts.append((ln, len(cells)))
        if counts and len({c for _, c in counts}) > 1:
            base = counts[0][1]
            bad = [f"第 {ln} 行 {c} 列" for ln, c in counts if c != base]
            issues.append(make_issue(
                "FMT-004", SEV_WARN, counts[0][0],
                f"markdown 表格列数不一致（首行 {base} 列；{'，'.join(bad)}）",
                suggestion="统一表格各行的列数",
                basis="同一表格内各行 | 分隔的列数应一致", group=G_FMT))

    for i, line in enumerate(lines, 1):
        if line.strip().startswith("|"):
            block.append((i, line.strip()))
        else:
            flush_block()
            block = []
    flush_block()
    return issues


# ---------------------------------------------------------------------------
# 规则组 7：合规敏感词
# ---------------------------------------------------------------------------

SEC_NEGATE_RE = re.compile(
    r"[不无未毋]|禁止|不得|不应|严禁|避免|拒绝|否定|否认|破除|打破|远离|杜绝")


def check_sensitive(lines, words):
    """命中合规敏感词（SEC-001）。

    三处修正：
    1. 同一起始位置的包含式命中（"稳赚" 与 "稳赚不赔"）只报最长的一条，
       避免一处表述刷出两条错误。
    2. 否定/免责语境（"公司不承诺保本保收益"）是在引用禁止性表述而不是作出承诺，
       降级为建议级并请人工确认，不再把合规声明本身判成违规。
    3. 词库条目缺字段不再 KeyError 打断整轮审核。
    """
    issues = []
    for i, line in enumerate(lines, 1):
        hits = {}
        for item in words:
            if not isinstance(item, dict):
                continue
            w = str(item.get("word") or "").strip()
            if not w:
                continue
            start = line.find(w)
            while start != -1:
                prev = hits.get(start)
                if prev is None or len(w) > len(prev[2]):
                    hits[start] = (start, start + len(w), w, item)
                start = line.find(w, start + 1)
        for start, _end, w, item in sorted(hits.values()):
            negated = bool(SEC_NEGATE_RE.search(line[max(0, start - 6):start]))
            basis = item.get("basis") or "合规敏感词库"
            if negated:
                issues.append(make_issue(
                    "SEC-001", SEV_INFO, i,
                    f"敏感词『{w}』出现在否定/免责表述中，请确认语境是否合规",
                    suggestion="若为声明不受保护/不承诺，请保留；若为宣传用语请删除",
                    basis=basis, group=G_SEC, semantic=True,
                    context=f"原文：{line.strip()[:60]}"))
                continue
            issues.append(make_issue(
                "SEC-001", SEV_ERROR, i,
                f"命中敏感词『{w}』（分组：{item.get('group') or '未分组'}）",
                suggestion="删除或改写该表述，不得作收益/保本类承诺",
                basis=basis, group=G_SEC))
    return issues


# ---------------------------------------------------------------------------
# 规则组 8：用户自定义规则
# ---------------------------------------------------------------------------

def load_custom_rules(extra_path=None, use_library=True):
    """加载自定义规则：规则库 + 可选的临时规则文件（追加，不覆盖）。"""
    rules = []
    if use_library:
        cfg = _load_json(CUSTOM_PATH, {"rules": []})
        rules.extend(cfg.get("rules", []) or [])
    if extra_path:
        p = Path(extra_path)
        if not p.exists():
            raise SystemExit(f"[audit] ✗ 自定义规则文件不存在: {extra_path}")
        cfg2 = _load_json(p, {"rules": []})
        extra = cfg2.get("rules", cfg2 if isinstance(cfg2, list) else []) or []
        rules.extend(extra)
    return [r for r in rules if isinstance(r, dict)]


def check_custom(doc, lines, title, rules, institution, template_id, data):
    """执行用户自定义规则（委托给 custom_rules 共享引擎，与合同审核同一套语义）。

    `doc` 与 `data` 保留在签名中是历史调用约定：区域文本只由 lines/title 决定，
    两者在求值阶段并不使用，调用方（manage_audit_rules / MCP）仍按原样传参。
    """
    return cr.evaluate_rules(
        rules, lines, title=title or "", institution=institution or "",
        template_id=template_id or "", report_unknown_scope=True)


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------

SEV_ICON = {SEV_ERROR: "❌", SEV_WARN: "⚠", SEV_INFO: "💡"}


def render_report(target, issues, meta):
    errors = [x for x in issues if x["severity"] == SEV_ERROR]
    warns = [x for x in issues if x["severity"] == SEV_WARN]
    infos = [x for x in issues if x["severity"] == SEV_INFO]
    semantic = [x for x in issues if x.get("semantic")]

    out = []
    out.append("=" * 64)
    out.append("公告审核报告")
    out.append("=" * 64)
    out.append("")
    out.append("一、审核对象")
    out.append(f"  文件: {target['file']}")
    for k, v in (meta or {}).items():
        out.append(f"  {k}: {v}")
    out.append(f"  模板: {target['template']}")
    out.append(f"  机构类型: {target['institution']}（来源: {target['institution_source']}）")
    out.append(f"  启用规则组: {target['enabled_groups']}")
    out.append("")

    def section(idx, name, icon, items):
        out.append(f"{idx}、{name} {icon}（共 {len(items)} 项）")
        if not items:
            out.append("  无")
            out.append("")
            return
        by_group = {}
        for it in items:
            by_group.setdefault(it.get("group") or "其他", []).append(it)
        n = 0
        for g in RULE_GROUPS + ("其他",):
            if g not in by_group:
                continue
            out.append(f"  【{g}】")
            for it in by_group[g]:
                n += 1
                loc = f"第 {it['line']} 行" if it["line"] else "-"
                out.append(f"  {n}. [{it['rule_id']}] {it['message']}")
                out.append(f"     位置: {loc}")
                if it["suggestion"]:
                    out.append(f"     建议: {it['suggestion']}")
                if it["basis"]:
                    out.append(f"     依据: {it['basis']}")
        out.append("")

    section("二", "错误", SEV_ICON[SEV_ERROR], errors)
    section("三", "警告", SEV_ICON[SEV_WARN], warns)
    section("四", "建议", SEV_ICON[SEV_INFO], infos)

    out.append(f"五、待语义复核项 🔍（共 {len(semantic)} 项）")
    if not semantic:
        out.append("  无（规则引擎未标记需人工/语义判断的条目）")
    else:
        out.append("  以下条目规则引擎无法确定，需按 references/custom-audit-rules.md 复核：")
        for n, it in enumerate(semantic, 1):
            loc = f"第 {it['line']} 行" if it["line"] else "-"
            out.append(f"  {n}. [{it['rule_id']}] {loc} {it['message']}")
    out.append("")

    if errors:
        verdict = "不通过"
    elif warns:
        verdict = "有条件通过"
    else:
        verdict = "通过"
    out.append("六、结论")
    out.append(f"  {verdict}")
    out.append(f"  统计: {len(errors)} 错误 / {len(warns)} 警告 / {len(infos)} 建议"
               f" / {len(semantic)} 待语义复核")
    if errors:
        out.append("  处理: 存在错误级问题，必须修正后重新审核，不得直接导出/发布")
    elif warns:
        out.append("  处理: 逐条确认警告项后方可放行")
    return "\n".join(out), verdict, {
        "错误": len(errors), "警告": len(warns), "建议": len(infos), "待语义复核": len(semantic)}


def write_semantic_brief(path, target, doc, lines, title, issues, meta):
    """输出交给 Claude 的语义复核任务简报。"""
    full_text = "\n".join(lines)
    semantic = [x for x in issues if x.get("semantic")]
    headings = [l.strip() for l in lines if re.match(r"^#{1,6}\s+", l.strip())]
    dates = tq.find_all_dates(full_text)
    # 同长度机构名在 set 里的相对顺序随哈希种子变化，截断到 12 个时简报会抖。
    orgs = sorted(set(ORG_NAME_RE.findall(full_text)),
                  key=lambda o: (-len(o), o))[:12]
    paras = split_paragraphs(full_text)

    md = []
    md.append("# 公告语义复核任务简报")
    md.append("")
    md.append("> 本简报由 `audit_announcement.py` 自动生成，供 Claude 按 "
              "`references/custom-audit-rules.md` 的清单做第二层语义复核。")
    md.append("> 规则引擎已完成形式化检查，以下是它**无法判定**、需要语义理解的部分。")
    md.append("")
    md.append("## 一、审核对象")
    md.append(f"- 文件：`{target['file']}`")
    for k, v in (meta or {}).items():
        md.append(f"- {k}：{v}")
    md.append(f"- 标题：{title or '(未识别)'}")
    md.append(f"- 机构类型：{target['institution']}（{target['institution_source']}）")
    md.append(f"- 模板：{target['template']}")
    md.append(f"- 全文段落数：{len(paras)}")
    md.append("")

    md.append("## 二、公告骨架")
    if headings:
        for h in headings:
            md.append(f"- {h}")
    else:
        md.append("- （无 markdown 标题层级）")
    md.append("")

    md.append("## 三、规则引擎标记的待复核条目")
    if not semantic:
        md.append("（无。仍请按第六节清单通读全文做独立判断。）")
    else:
        for n, it in enumerate(semantic, 1):
            loc = f"第 {it['line']} 行" if it["line"] else "-"
            md.append(f"{n}. **[{it['rule_id']}]** {loc}｜{it['message']}")
            if it.get("suggestion"):
                md.append(f"   - 规则建议：{it['suggestion']}")
            md.append("   - **待你判断**：该条是真实问题还是规则误报？给出结论与理由。")
    md.append("")

    md.append("## 四、全文日期清单（用于交叉核对时间线）")
    if dates:
        for d in dates:
            flag = "" if d["valid"] else "  ⚠**无效日期**"
            md.append(f"- 第 {d['line']} 行：`{d['raw']}` → {d['date']}{flag}")
    else:
        md.append("- （未检测到日期）")
    md.append("")

    md.append("## 五、出现的主体名称")
    if orgs:
        for o in orgs:
            md.append(f"- {o}")
    else:
        md.append("- （未识别到机构名称）")
    md.append("")

    md.append("## 六、复核清单（逐项作答）")
    md.append("请阅读 `references/custom-audit-rules.md` 获取完整判定标准，并就下列六维逐项给出结论：")
    md.append("")
    md.append("1. **内容相关性**：是否存在与本公告事项无关的段落？（第三节标记项重点看）")
    md.append("2. **逻辑一致性**：事实、因果、前后表述是否自洽？数据与文字描述是否互相印证？")
    md.append("3. **日期时间线**：第四节日期是否构成合理时间线？落款是否晚于全部已述事件？")
    md.append("4. **措辞得体性**：是否有夸大、承诺、主观评价、口语化或不合公文语体的表述？")
    md.append("5. **主体一致性**：第五节主体是否都与本次事项相关？称谓全文是否统一？")
    md.append("6. **信息完整性**：作为该类公告，是否缺少必备要素（依据、影响、风险提示、联系方式）？")
    md.append("")
    md.append("## 七、公告全文")
    md.append("")
    md.append("```markdown")
    md.append(full_text)
    md.append("```")

    Path(path).write_text("\n".join(md), encoding="utf-8")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="公告逻辑/措辞/相关性/格式审核（确定性规则引擎）")
    parser.add_argument("--input", required=True,
                        help="公告文件（.md/.txt/.json/.docx/.pdf）")
    parser.add_argument("--template", help="模板 id（templates/ 下）")
    parser.add_argument("--institution", help="机构类型（优先级高于模板与内容推断）")
    parser.add_argument("--data", help="生成公告时收集的字段数据 JSON")
    parser.add_argument("--preset", help="风格预设 id（仅 .docx 输入时比对字体字号）")
    parser.add_argument("--custom-rules",
                        help="额外的自定义规则 JSON（追加到规则库之上，本次生效不落库）")
    parser.add_argument("--no-custom-rules", action="store_true",
                        help="忽略 rules/custom-rules.json 规则库")
    parser.add_argument("--output", help="审核报告 JSON 输出路径")
    parser.add_argument("--llm",
                        choices=("local", "claude"), default="claude",
                        help="语义复核使用的模型：local（本地大模型）/ claude（默认）")
    parser.add_argument("--llm-model",
                        help="本地大模型名称（如 qwen2.5:7b）")
    parser.add_argument("--llm-endpoint",
                        help="本地大模型端点（如 http://localhost:11434/v1）")
    parser.add_argument("--offline", action="store_true",
                        help="强制纯离线模式：跳过所有 LLM 调用，仅使用确定性规则引擎")
    parser.add_argument("--semantic-brief",
                        help="语义复核任务简报输出路径（.md），供 Claude 二次复核")
    return parser.parse_args(argv)



# ---------------------------------------------------------------------------
# v1.0.8 新增：增强逻辑审核 (LOG-007/008/009)
# ---------------------------------------------------------------------------

def _split_sentences(text):
    """按句末标点/换行切句，返回 [{"line": 起始行号, "text": 句子}]。"""
    out = []
    line = 1
    buf = []
    buf_line = 1

    def flush():
        if buf and "".join(buf).strip():
            out.append({"line": buf_line, "text": "".join(buf).strip()})
        buf.clear()

    for ch in text:
        if ch == "\n":
            flush()
            line += 1
            buf_line = line
            continue
        buf.append(ch)
        if ch in "。；;！!？?":
            flush()
            buf_line = line
    flush()
    return out


def _affirmed(text, pattern, neg_window=4):
    """pattern 有命中，且命中处前面 neg_window 字内没有否定词。"""
    for m in re.finditer(pattern, text):
        head = text[max(0, m.start() - neg_window):m.start()]
        if not re.search(r"未|不|无|非", head):
            return True
    return False


def _format_amount_yuan(val):
    """把以元为单位的金额格式化成自带量级的字符串（"1.2亿元"/"3,000万元"/"12,345元"）。

    旧的 _format_wan 返回不带单位的数字，调用方再补 "万元"，遇到亿元金额就输出
    "12,000亿万元" 这种自相矛盾的字符串。
    """
    val = float(val or 0)
    if abs(val) >= 100000000:
        return f"{val / 100000000:,.4f}".rstrip("0").rstrip(".") + "亿元"
    if abs(val) >= 10000:
        return f"{val / 10000:,.4f}".rstrip("0").rstrip(".") + "万元"
    return f"{val:,.2f}".rstrip("0").rstrip(".") + "元"


def check_logic_enhanced(doc, lines, data):
    """LOG-007/008/009：金额大小写一致性、三会决议矛盾、关联交易审议权限。"""
    issues = []
    full_text = "\n".join(lines)

    # LOG-007 金额大小写不一致
    # 位置就近配对 + 按 元/万/万元/亿/亿元 换算。旧实现有两处硬伤：
    # int("3,000.5") 抛 ValueError 会打断整轮审核；AMOUNT_ARABIC_RE 只认 "万元"，
    # 亿元金额永远配不上对。另外旧写法对每个邻近阿拉伯数字都报一次，一条大写
    # 金额能被刷出三条重复错误。
    upper_matches = [(m.start(1), m.group(1)) for m in CN_AMOUNT_RE.finditer(full_text)]
    arabic_matches = []
    for m in ARABIC_AMOUNT_RE.finditer(full_text):
        try:
            value = float(m.group(1).replace(",", "")) * _ARABIC_SCALE[m.group(2)]
        except (ValueError, KeyError):
            continue
        arabic_matches.append((m.start(1), m.group(0), round(value, 2)))
    for u_pos, upper_text in upper_matches:
        upper_val = cn_amount_to_number(upper_text)
        if upper_val is None:
            continue
        nearby = [a for a in arabic_matches if abs(a[0] - u_pos) < 200]
        if not nearby:
            continue
        _, a_raw, a_val = min(nearby, key=lambda a: abs(a[0] - u_pos))
        if abs(upper_val - a_val) > 0.5:
            line_no = full_text[:u_pos].count("\n") + 1
            issues.append(make_issue(
                "LOG-007", SEV_ERROR, line_no,
                f"金额大小写不一致：大写『{upper_text}』（{_format_amount_yuan(upper_val)}）"
                f"与阿拉伯数字『{a_raw}』（{_format_amount_yuan(a_val)}）不匹配",
                suggestion="核对金额的大小写表述，确保一致",
                basis="正式公文中金额大小写应相互印证，不一致属重大瑕疵",
                group=G_LOG))

    # LOG-008 三会决议矛盾
    # 旧写法在整篇文本上跑 `董事会.*?审议通过` / `股东大会.*?未通过`，`.*?` 会跨句
    # 拖到很远处才命中，"董事会审议通过了该议案。公司历史上从未否决过任何提案" 这类
    # 毫无矛盾的公告直接被报成 错误。改为逐句判定并排除"尚需提交股东大会审议"等
    # 正常的前置审批表述，同时把命中行号和原文带进报告。
    sents = _split_sentences(full_text)
    board_pass = [s for s in sents if "董事会" in s["text"]
                  and _affirmed(s["text"], r"审议通过|决议通过|获通过")]
    shareholder_reject = [
        s for s in sents
        if "股东大会" in s["text"]
        and re.search(r"未通过|未获通过|否决|不批准|未批准", s["text"])
        and not re.search(r"尚[未须需]|待提交|须提交|提请.{0,10}审议|提交.{0,10}审议", s["text"])
    ]
    supervisor_contradict = [s for s in sents
                             if "监事会" in s["text"]
                             and re.search(r"不符合|反对|有异议|提出异议", s["text"])]
    if board_pass and shareholder_reject:
        issues.append(make_issue(
            "LOG-008", SEV_ERROR, shareholder_reject[0]["line"],
            "三会决议可能存在矛盾：董事会审议通过的事项被股东大会否决，"
            "请确认正文是否准确反映了各会决议结果",
            suggestion="核对董事会决议与股东大会决议的表述，确保逻辑自洽",
            basis="三会（董事会/监事会/股东大会）决议之间不得相互矛盾",
            group=G_LOG, semantic=True,
            context=f"通过：{board_pass[0]['text'][:60]}｜否决：{shareholder_reject[0]['text'][:60]}"))
    if board_pass and supervisor_contradict:
        issues.append(make_issue(
            "LOG-008", SEV_WARN, supervisor_contradict[0]["line"],
            "三会决议可能存在矛盾：董事会审议通过但监事会提出异议",
            suggestion="确认监事会对该事项的意见并在公告中如实披露",
            basis="监事会意见与董事会决议有冲突时应在公告中如实披露",
            group=G_LOG, semantic=True,
            context=f"监事会意见：{supervisor_contradict[0]['text'][:60]}"))

    # LOG-009 关联交易金额与审议权限不匹配
    # 上市公司关联交易金额超过净资产5%需股东大会审议
    related_amount_m = re.search(
        r"关联交易.*?金额[^\d]*([0-9,]+(?:\.[0-9]+)?)\s*(亿元|万元|亿|万)", full_text)
    board_only = re.search(
        r"(?:经公司董事会审议通过[^。]{0,100}关联交易|关联交易[^。]{0,100}经公司董事会审议通过)", full_text)
    shareholder_mentioned = bool(re.search(r"股东大会审议|提交股东大会", full_text))
    negated_context = bool(re.search(r"(?:无需|不需|不必|无须)\s*(?:提交\s*)?股东大会", full_text))
    no_shareholder = not shareholder_mentioned or negated_context
    if related_amount_m and board_only and no_shareholder:
        # 旧写法 int("3,000.5") 直接抛 ValueError；且正则只认万元，
        # "关联交易金额1.5亿元" 完全不进这条检查。
        try:
            amount_yuan = (float(related_amount_m.group(1).replace(",", ""))
                           * _ARABIC_SCALE[related_amount_m.group(2)])
        except (ValueError, KeyError):
            amount_yuan = 0.0
        if amount_yuan > 3000 * 10000:  # 一般标准：3000万元以上关联交易需股东大会
            issues.append(make_issue(
                "LOG-009", SEV_WARN, None,
                f"关联交易金额 {_format_amount_yuan(amount_yuan)} 较大，"
                f"但正文仅提及董事会审议通过，未提及股东大会审议",
                suggestion="确认该关联交易是否达到股东大会审议标准，"
                          "如达到应在公告中披露股东大会审议情况",
                basis="《股票上市规则》：重大关联交易需经股东大会审议批准",
                group=G_LOG, semantic=True))

    return issues


# ---------------------------------------------------------------------------
# v1.0.8 新增：增强措辞审核 (WORD-011/012)
# ---------------------------------------------------------------------------

BOOK_TITLE_RE = re.compile(r'(?:根据|依据|按照|依照|参照|符合|违反)\s*'
                           r'(?!(?:《[^》]+》))'
                           r'([\u4e00-\u9fff]{2,12}?(?:法|条例|办法|规定|规则|细则'
                           r'|指引|通知|意见|办法（试行）))')


def _is_generic_law_ref(name: str) -> bool:
    """『相关规定』『本基金合同规定』这类泛指不是法规名称，无需书名号。"""
    if name.startswith(("本", "该", "上述", "前述", "相关", "有关", "其他", "现行")):
        return True
    return name.endswith("规定") and any(
        w in name for w in ("合同", "协议", "章程", "制度", "基金"))



# ---------------------------------------------------------------------------
# v1.0.8b 新增：深度逻辑审核 (LOG-010/011/012)
# ---------------------------------------------------------------------------

PCT_GROUP_KW_RE = re.compile(r"持股|股权|股份|占比|比例|构成|结构")
# 增速/合计类分句不参与分项加总：把"同比增长5%"和"合计100%"混进股权结构求和是误报主因。
PCT_NOISE_RE = re.compile(r"增长|下降|上升|减少|同比|环比|涨幅|跌幅|合计|总计|总额")


def _paragraph_spans(text):
    """按空行切段，返回 [(起始偏移, 结束偏移, 段落文本)]。"""
    spans = []
    pos = 0
    for m in re.finditer(r"\n[ \t]*\n", text):
        if text[pos:m.start()].strip():
            spans.append((pos, m.start(), text[pos:m.start()]))
        pos = m.end()
    if text[pos:].strip():
        spans.append((pos, len(text), text[pos:]))
    return spans


def check_logic_deep(doc, lines, data):
    """LOG-010/011/012：百分比加总、数据矛盾、每股指标校验。"""
    issues = []
    full_text = "\n".join(lines)

    # LOG-010 百分比加总校验
    # 旧写法从命中点固定往后截 300 字，会跨过句号把下一段的毛利率/同比增速一起
    # 加进来，加总的百分数和被检查的股权结构根本无关 —— 报告出来的偏离是纯误报。
    # 现按"含占比关键词的句子"取数：冒号引出的表格/清单并入其后所有行，
    # 增速与合计类分句不参与求和。
    for p_start, p_end, para in _paragraph_spans(full_text):
        base_line = full_text[:p_start].count("\n") + 1
        para_lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
        for i, ln in enumerate(para_lines):
            if not PCT_GROUP_KW_RE.search(ln):
                continue
            # 冒号行或"本身不含百分比"的关键词行（表头/清单标题）把其后所有行并入，
            # 否则 markdown 表格的分项数字会被表头一行挡掉，整张表都取不到数。
            if ln.endswith(("：", ":")) or not re.search(r"\d+(?:\.\d+)?\s*%", ln):
                region = "\n".join(para_lines[i:])
            else:
                region = ln
            vals = []
            for piece in re.split(r"[。！？!?]", region):
                if not PCT_GROUP_KW_RE.search(piece):
                    continue
                for clause in re.split(r"[，,、；;]", piece):
                    if not clause or PCT_NOISE_RE.search(clause):
                        continue
                    vals.extend(float(p) for p in
                                re.findall(r'(\d+(?:\.\d+)?)\s*%', clause))
            if len(vals) < 3:
                continue
            total = sum(vals)
            if 95 <= total <= 105:
                continue
            line_no = base_line + i
            # 明显偏离（<80 或 >120）报警告；灰色区间（80-95 / 105-120）报建议级，
            # 避免加总 90% 这类明显失衡被静默放过（此前两个条件都不命中会漏报）。
            sev = SEV_WARN if total < 80 or total > 120 else SEV_INFO
            issues.append(make_issue(
                "LOG-010", sev, line_no,
                f"{PCT_GROUP_KW_RE.search(ln).group(0)}各分项百分比加总约{total:.1f}%，"
                f"偏离100%较远，请核实",
                suggestion="核实各分项占比数据，确保加总合理（允许四舍五入偏差）",
                basis="持股比例/股权结构等分项加总应接近100%",
                group=G_LOG, semantic=True,
                context="、".join(f"{v:g}%" for v in vals[:8])))

    # LOG-011 数据矛盾：增长率与绝对值不匹配
    growth_pct = re.findall(
        r'(?:增长|上升|增加|提高)\s*(\d+(?:\.\d+)?)\s*%', full_text)
    # 金额统一归一化到万元，避免基期用"亿元"、增长额用"万元"时计算偏差
    def _to_wan(amount, unit):
        val = float(amount.replace(',', ''))
        return val * 10000 if unit == '亿元' else val

    def _fmt_wan(v):
        return f"{v / 10000:.2f}亿元" if v >= 10000 else f"{v:.0f}万元"

    growth_abs = re.findall(
        r'(?:增长|上升|增加|提高)\s*(?:了|约|近)?\s*([0-9,]+(?:\.[0-9]+)?)\s*(万元|亿元)',
        full_text)
    base = re.findall(
        r'(?:为|达|实现|完成|约|近)\s*([0-9,]+(?:\.[0-9]+)?)\s*(万元|亿元)',
        full_text)
    if growth_pct and growth_abs and base:
        try:
            pct_val = float(growth_pct[0])
            abs_val = _to_wan(*growth_abs[0])
            base_val = _to_wan(*base[0])
            if base_val > 0:
                implied_pct = abs_val / base_val * 100
                if abs(implied_pct - pct_val) > 10:
                    exp_abs = base_val * pct_val / 100
                    issues.append(make_issue(
                        "LOG-011", SEV_WARN, None,
                        f"增长数据可能矛盾：增长率{pct_val}%对应绝对增长约{_fmt_wan(exp_abs)}，但正文称增长{_fmt_wan(abs_val)}",
                        suggestion="核实增长率与增长绝对值是否匹配，确保数据口径一致",
                        basis="同一公告中增长率与绝对值应相互印证",
                        group=G_LOG, semantic=True))
        except (ValueError, IndexError, ZeroDivisionError):
            pass

    # LOG-012 每股指标校验
    eps_m = re.search(
        r'(?:每股收益|基本每股收益|EPS)\s*(?:为|约|达)?\s*([0-9]+(?:\.[0-9]+)?)\s*元',
        full_text)
    net_profit_m = re.search(
        r'(?:净利润|归属于.*?净利润)\s*(?:为|约|达)?\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:亿元|万元)',
        full_text)
    shares_m = re.search(
        r'(?:总股本|发行在外.*?股数|股本总数)\s*(?:为|约|达)?\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:亿股|万股)',
        full_text)
    if eps_m and net_profit_m and shares_m:
        try:
            eps = float(eps_m.group(1))
            np_str = net_profit_m.group(1).replace(',', '')
            shares_str = shares_m.group(1).replace(',', '')
            np = float(np_str)
            shares = float(shares_str)
            if '亿元' in net_profit_m.group(0):
                np *= 100000000
            else:
                np *= 10000
            if '亿股' in shares_m.group(0):
                shares *= 100000000
            else:
                shares *= 10000
            if shares > 0:
                calc_eps = np / shares
                if abs(calc_eps - eps) / max(eps, 0.01) > 0.2:
                    n_fmt = f"{np:,.0f}"
                    s_fmt = f"{shares:,.0f}"
                    issues.append(make_issue(
                        "LOG-012", SEV_WARN, None,
                        f"每股收益可能不一致：披露EPS={eps}元，但根据净利润{n_fmt}元/股本{s_fmt}股计算的EPS约{calc_eps:.3f}元",
                        suggestion="核实每股收益计算口径（基本/稀释）、净利润口径（归母/扣非）是否与股本数匹配",
                        basis="每股收益应等于净利润除以总股本",
                        group=G_LOG, semantic=True))
        except (ValueError, IndexError, ZeroDivisionError):
            pass

    return issues


# ---------------------------------------------------------------------------
# v1.0.8b 新增：增强措辞 (WORD-013) 与 emoji 检测 (REL-010)、增强日期 (DATE-011)
# ---------------------------------------------------------------------------

EN_MIX_RE = re.compile(
    r'[\u4e00-\u9fff]{2,}(?:EPS|ROE|ROA|PE|PB|PS|EBIT|EBITDA|IPO|M&A|CEO|CFO|COO|FY|Q[1-4]|H[1-2])'
    r'|(?:EPS|ROE|ROA|PE|PB|PS|EBIT|EBITDA|IPO|M&A|CEO|CFO|COO|FY)\s*[\u4e00-\u9fff]',
)


def check_wording_deep(doc, lines, title):
    """WORD-013：中英文术语混用（中文公告应使用中文术语）。"""
    issues = []
    full_text = "\n".join(lines)
    cn_terms = {
        'EPS': '每股收益', 'ROE': '净资产收益率', 'ROA': '总资产收益率',
        'PE': '市盈率', 'PB': '市净率', 'PS': '市销率',
        'EBIT': '息税前利润', 'EBITDA': '税息折旧摊销前利润',
        'IPO': '首次公开发行', 'CEO': '首席执行官', 'CFO': '首席财务官',
        'COO': '首席运营官', 'M&A': '并购', 'FY': '财年',
    }
    for m in EN_MIX_RE.finditer(full_text):
        matched = m.group(0)
        for en, cn in cn_terms.items():
            if en in matched:
                line_no = full_text[:m.start()].count("\n") + 1
                issues.append(make_issue(
                    "WORD-013", SEV_INFO, line_no,
                    f"中英文术语混用，建议使用中文规范术语『{cn}』替代『{en}』",
                    suggestion=f"将『{en}』替换为『{cn}』",
                    basis="中文公告应使用规范的中文金融术语，便于投资者阅读",
                    group=G_WORD))
                break
    return issues


# ---------------------------------------------------------------------------
# v1.0.8b 新增：REL-010 emoji/不规范符号 + DATE-011 报告期矛盾
# ---------------------------------------------------------------------------

# 注意：❤(U+2764)、⭐(U+2B50) 只能出现在 EMOJI_RE 里。若同时出现在
# ILLEGAL_SYMBOLS_RE，同一字符会被重复报告（一条错误级 + 一条建议级）。
EMOJI_RE = re.compile(
    r'[\U0001F300-\U0001F9FF]'
    r'|[\u2600-\u27BF]'
    r'|[\u2702-\u27B0]'
    r'|\u2B50'
    r'|[\uFE00-\uFE0F]',
)

# 仅保留版权/商标等正式符号：© ® ™（建议级，确认是否必要）
ILLEGAL_SYMBOLS_RE = re.compile(
    r'[\u00A9\u00AE\u2122]',
)


def check_relevance_deep(doc, lines, title, data):
    """REL-010：检测emoji和不规范符号。"""
    issues = []
    full_text = "\n".join(lines)

    for m in EMOJI_RE.finditer(full_text):
        ch = m.group(0)
        line_no = full_text[:m.start()].count("\n") + 1
        issues.append(make_issue(
            "REL-010", SEV_ERROR, line_no,
            f"公告中出现emoji或表情符号（U+{ord(ch):04X}），正式公文不应包含此类字符",
            suggestion="删除该emoji符号",
            basis="公告为正式披露文书，不应包含emoji、表情符号等非正式字符",
            group=G_REL))

    for m in ILLEGAL_SYMBOLS_RE.finditer(full_text):
        ch = m.group(0)
        line_no = full_text[:m.start()].count("\n") + 1
        issues.append(make_issue(
            "REL-010", SEV_INFO, line_no,
            f"公告中出现特殊符号『{ch}』，请确认是否有必要保留",
            suggestion="如非必要请删除",
            basis="公告正文中通常不需要特殊版权/商标符号",
            group=G_REL))

    return issues


def check_dates_deep(doc, lines, data, input_path):
    """DATE-011：报告期与发布日期矛盾。

    发布日期取落款日期（复用 detect_signature_dates，会跳过"报告期/期间"等
    非落款行），避免短文档把正文日期（如"报告期：2026年1月1日…"）误当作
    发布日期。报告期截止日优先按完整区间的结束日期判定；无区间时按期间
    关键词判定，半年度须先于年度判断（"半年度"包含子串"年度"，先判半年度
    才不会把半年报误判为全年 12 月 31 日）。
    """
    issues = []
    full_text = "\n".join(lines)

    report_period = re.search(
        r'(?:报告期|会计期间|财务期间|覆盖期间)\s*[:：]?\s*'
        r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*[至\-]\s*'
        r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        full_text)
    if not report_period:
        # 只在"定期报告"语境下把 2025年年度报告 认定为报告期。旧写法一条
        # `(\d{4})年(?:年度|半年度…)` 会把"2026年度股东大会决议公告"当成报告期，
        # 推出 2026-12-31 的截止日，再拿实际发布日去比，正常公告被判成 错误。
        report_period = re.search(
            r'(\d{4})\s*年(?:度)?\s*'
            r'(半年度报告|年度报告|季度报告|第[一二三四]季度报告|年报|半年报|中报|季报)',
            full_text)

    sig_dates = [d for d in detect_signature_dates(lines) if d["valid"] and d["date"]]
    if not sig_dates:
        return issues
    publish_date = max(d["date"] for d in sig_dates)

    if not report_period:
        return issues
    try:
        rp_text = report_period.group(0)
        if report_period.lastindex is not None and report_period.lastindex >= 6:
            # 完整区间：直接用区间结束日作为报告期截止日
            expected_end = date(
                int(report_period.group(4)),
                int(report_period.group(5)),
                int(report_period.group(6)),
            )
        else:
            rp_year = int(report_period.group(1))
            if '半年度' in rp_text or '半年报' in rp_text:
                expected_end = date(rp_year, 6, 30)
            elif '第三季度' in rp_text:
                expected_end = date(rp_year, 9, 30)
            elif '第四季度' in rp_text:
                expected_end = date(rp_year, 12, 31)
            elif '第一季度' in rp_text:
                expected_end = date(rp_year, 3, 31)
            elif '年度' in rp_text or '年报' in rp_text:
                expected_end = date(rp_year, 12, 31)
            else:
                expected_end = None

        if expected_end and publish_date < expected_end:
            rp_line = full_text[:report_period.start()].count("\n") + 1
            issues.append(make_issue(
                "DATE-011", SEV_ERROR, rp_line,
                f"发布日期（{publish_date}）早于报告期截止日（{expected_end}），报告期数据尚未产生",
                suggestion="确认公告发布日期是否正确，定期报告应在报告期结束后发布",
                basis="定期报告的发布日期必须在报告期截止日之后",
                group=G_DATE,
                context=f"报告期表述：{report_period.group(0)[:40]}｜落款日期：{publish_date}"))
    except (ValueError, AttributeError):
        pass

    return issues


def check_wording_enhanced(doc, lines, title):
    """WORD-011/012：法律条文引用格式、金额单位混用。"""
    issues = []

    # WORD-011 法律条文引用缺少书名号
    full_text = "\n".join(lines)
    for m in BOOK_TITLE_RE.finditer(full_text):
        law_name = m.group(1)
        if _is_generic_law_ref(law_name):
            continue
        line_no = full_text[:m.start()].count("\n") + 1
        issues.append(make_issue(
            "WORD-011", SEV_WARN, line_no,
            f"法律条文『{law_name}』引用缺少书名号《》，应为『《{law_name}》』",
            suggestion=f"将『{law_name}』改为『《{law_name}》』",
            basis="公文规范：引用法律、法规、规章、规范性文件应加书名号",
            group=G_WORD))

    # WORD-012 金额单位混用（同一段落内万元/亿元混用）
    paras = split_paragraphs("\n".join(lines))
    for ln, para in paras:
        wan = len(re.findall(r'\d[\d,]*\s*万元', para))
        yi = len(re.findall(r'\d[\d,]*\s*亿元', para))
        if wan > 0 and yi > 0:
            issues.append(make_issue(
                "WORD-012", SEV_INFO, ln,
                f"同一段落内混用『万元』（{wan}处）与『亿元』（{yi}处），"
                f"建议统一计量单位以便阅读",
                suggestion="将金额统一为一种计量单位（如均为万元或均为亿元）",
                basis="同一段落内金额单位应尽量统一，减少读者换算负担",
                group=G_WORD))

    return issues


# ---------------------------------------------------------------------------
# v1.0.8 新增：增强相关性审核 (REL-008/009)
# ---------------------------------------------------------------------------

AI_TRACE_PATTERNS = [
    (r'(?:作为|我是)(?:AI|人工智能|语言模型|大模型)', "AI身份声明"),
    (r'根据我的理解', "AI常见开场白"),
    (r'这是一个很好的问题', "AI常见回应句式"),
    (r'希望(?:这个|这些)信息对您有', "AI常见结尾语"),
    (r'请注意[，,]以上内容仅供', "AI免责声明残留"),
    (r'如果您(?:有任何|还有)其他问题', "AI客服句式"),
    (r'(?:当然|好的)[，,](?:以下是|我来).{0,20}(?:公告|通知|报告)', "AI任务确认句式"),
    (r'根据您的要求[，,](?:我|以下)', "AI任务执行标记"),
]

PERSONAL_INFO_PATTERNS = [
    (r'身份证(?:号码|号|编号)\s*[:：]?\s*[0-9Xx]{15,18}', "身份证号"),
    (r'(?:手机|电话|联系)(?:号码)?\s*[:：]?\s*1[3-9]\d{9}', "手机号码"),
    (r'银行卡(?:号|号码)?\s*[:：]?\s*\d{16,19}', "银行卡号"),
    (r'家庭住址\s*[:：]?\s*\S{10,40}', "家庭住址"),
]


def check_relevance_enhanced(doc, lines, title, data):
    """REL-008/009：AI生成痕迹、个人信息泄露。"""
    issues = []
    full_text = "\n".join(lines)

    # REL-008 AI生成痕迹
    for pattern, desc in AI_TRACE_PATTERNS:
        for m in re.finditer(pattern, full_text):
            line_no = full_text[:m.start()].count("\n") + 1
            issues.append(make_issue(
                "REL-008", SEV_ERROR, line_no,
                f"检测到AI生成痕迹（{desc}）：『{m.group(0)[:50]}』",
                suggestion="删除AI辅助生成的提示性文字，仅保留公告正文内容",
                basis="对外正式公告不应含AI工具的操作提示、回应句式等非公告内容",
                group=G_REL, context=m.group(0)[:80]))

    # REL-009 个人信息泄露
    for pattern, desc in PERSONAL_INFO_PATTERNS:
        for m in re.finditer(pattern, full_text):
            line_no = full_text[:m.start()].count("\n") + 1
            # 检查是否有正当披露理由（如：董监高简历中的身份证号、联系方式等）
            context_start = max(0, m.start() - 30)
            context_end = min(len(full_text), m.end() + 30)
            ctx = full_text[context_start:context_end]
            if re.search(r'(?:董事会|监事会|高管|简历|信息披露)', ctx):
                continue  # 在合法披露语境中，不报
            issues.append(make_issue(
                "REL-009", SEV_WARN, line_no,
                f"疑似包含个人敏感信息（{desc}），请确认是否有必要在公告中披露",
                suggestion="脱敏处理（如隐去部分数字）或删除非必要的个人信息",
                basis="《个人信息保护法》：未经同意不得公开他人个人信息；"
                      "公告中确需披露的应做脱敏处理",
                group=G_REL, context=m.group(0)[:30] + "***"))

    return issues


# ---------------------------------------------------------------------------
# v1.0.8 新增：增强日期审核 (DATE-010)
# ---------------------------------------------------------------------------

def check_dates_enhanced(doc, lines, data, input_path):
    """DATE-010：落款日期与正文全部事件日期逐一比对。"""
    issues = []
    full_text = "\n".join(lines)

    # 提取所有事件日期（排除落款日期）
    effective_tail = min(SIGN_TAIL_LINES, max(3, len(lines) // 2))
    tail_start = max(0, len(lines) - effective_tail)
    # tail_start 是 0-based 下标，find_all_dates 的 line 是 1-based 行号。
    # 直接拿 tail_start 当行号边界会多吞掉正文最后一行（差一）。
    tail_boundary = tail_start + 1
    all_dates = find_all_dates(full_text)
    tail_dates = find_all_dates("\n".join(lines[tail_start:]))

    # 落款日期
    sig_dates_raw = [d for d in tail_dates if d["valid"] and d["date"]]
    if not sig_dates_raw:
        return issues
    # 取最后一个有效日期作为落款日期（排除正文中的"公告日期：X"声明）
    sig_date = sig_dates_raw[-1]["date"]

    # 按事件关键词筛选正文中的事件日期
    event_keywords = re.compile(
        r'(?:召开|举行|签署|签订|通过|批准|决议|发生|完成|到账|支付|登记|公告)'
        r'|(?:于\s*\d{4})'
    )
    event_dates = []
    for d in all_dates:
        if not d["valid"] or not d["date"]:
            continue
        # 跳过落款区域的日期
        if d["line"] >= tail_boundary:
            continue
        # 跳过正文明示的公告日期声明
        line_text = lines[d["line"] - 1] if d["line"] <= len(lines) else ""
        if re.search(r'(?:公告日期|披露日期|发布日期)\s*[:：]', line_text):
            continue
        # 尚未发生的事件（"拟于2026年11月5日召开"）晚于落款是正常的，不是时间线矛盾
        if FUTURE_MARK_RE.search(line_text):
            continue
        # 检查附近是否有事件关键词
        ctx_start = max(0, d["line"] - 3)
        ctx_end = min(len(lines), d["line"] + 2)
        ctx = "\n".join(lines[ctx_start:ctx_end])
        if event_keywords.search(ctx):
            event_dates.append(d)

    # 逐一比对
    violations = []
    for ed in event_dates:
        if ed["date"] and ed["date"] > sig_date:
            violations.append(ed)

    if violations:
        detail = "、".join(
            f"第{vd['line']}行『{vd['raw']}』({vd['date']})"
            for vd in violations[:5]
        )
        if len(violations) > 5:
            detail += f" 等共 {len(violations)} 处"
        issues.append(make_issue(
            "DATE-010", SEV_ERROR, violations[0]["line"],
            f"落款日期({sig_date})早于正文中 {len(violations)} 个事件日期：{detail}",
            suggestion="核对事件日期与落款日期，落款日期不应早于任何已发生事件",
            basis="公告落款日期应不早于全部已述事件日期，否则时间线矛盾",
            group=G_DATE))

    return issues


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    args = parse_args(argv)

    doc, doc_issues, doc_meta = load_input(args.input, args.preset)

    template = None
    if args.template:
        template = find_template(args.template)

    data = None
    if args.data:
        dp = Path(args.data)
        if not dp.exists():
            raise SystemExit(f"[audit] ✗ data 文件不存在: {args.data}")
        data = json.loads(dp.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise SystemExit("[audit] ✗ data JSON 顶层必须是 object")

    lines = doc["content"].splitlines()
    if args.institution:
        institution, inst_source = args.institution, "参数指定"
    elif template and template.get("institution_type"):
        institution, inst_source = template["institution_type"], "模板"
    else:
        title_hint = detect_title(doc, lines)
        institution = infer_institution(title_hint, doc["content"], doc.get("stock_code", ""))
        inst_source = "内容推断"

    switches, words = load_rule_config(institution)
    title = detect_title(doc, lines)

    issues = []
    if switches.get(G_DOC, True):
        issues += doc_issues
    if switches.get(G_COMP, True):
        issues += check_completeness(doc, lines, template, data)
    if switches.get(G_LOG, True):
        issues += check_logic(doc, lines, data)
        # LOG-006 数据勾稽一致性（规则驱动，配置在 logic-balance.json）
        issues += check_logic_balance(lines, _load_json(LOG_BALANCE_PATH, {}))
        # LOG-007/008/009 金额大小写、三会矛盾、关联交易权限
        issues += check_logic_enhanced(doc, lines, data)
        # LOG-010/011/012 百分比加总、数据矛盾、每股校验
        issues += check_logic_deep(doc, lines, data)
    if switches.get(G_DATE, True):
        issues += check_dates(doc, lines, data, args.input)
        # DATE-010 落款与所有事件日期逐一比对
        issues += check_dates_enhanced(doc, lines, data, args.input)
        # DATE-011 报告期与发布日期矛盾
        issues += check_dates_deep(doc, lines, data, args.input)
    if switches.get(G_WORD, True):
        issues += check_wording(doc, lines, title)
        # WORD-011/012 法律引用格式、金额单位混用
        issues += check_wording_enhanced(doc, lines, title)
        # WORD-013 中英文术语混用
        issues += check_wording_deep(doc, lines, title)
    if switches.get(G_REL, True):
        issues += check_relevance(doc, lines, title, data)
        # REL-008/009 AI生成痕迹、个人信息泄露
        issues += check_relevance_enhanced(doc, lines, title, data)
        # REL-010 emoji/不规范符号
        issues += check_relevance_deep(doc, lines, title, data)
    if switches.get(G_FMT, True):
        issues += check_format(doc, lines, title)
    if switches.get(G_SEC, True):
        issues += check_sensitive(lines, words)
    if switches.get(G_USER, True):
        custom = load_custom_rules(args.custom_rules, use_library=not args.no_custom_rules)
        issues += check_custom(doc, lines, title, custom, institution,
                               args.template, data)

    # 规则文件加载失败必须显式出现在报告里：否则该组规则整轮没跑，
    # 报告却输出"通过"，等于给出未经完整校验的结论。
    for msg in dict.fromkeys(RULE_LOAD_FAILURES):
        issues.append(make_issue(
            "SYS-001", SEV_WARN, None,
            f"规则装载不完整：{msg}",
            suggestion="修复该规则文件后重新审核；本轮结论不包含该文件的规则",
            basis="规则文件缺失或解析失败时审核覆盖不完整，不应视为已通过",
            group=G_COMP))
    RULE_LOAD_FAILURES.clear()

    enabled = [g for g in RULE_GROUPS if switches.get(g, True)]
    target = {
        "file": str(args.input),
        "template": (f"{template['template_id']}（{template.get('name_cn', '')}）"
                     if template else "未指定"),
        "institution": institution,
        "institution_source": inst_source,
        "enabled_groups": "/".join(enabled),
    }
    report_text, verdict, stats = render_report(target, issues, doc_meta)
    print(report_text)

    if args.semantic_brief:
        write_semantic_brief(args.semantic_brief, target, doc, lines, title, issues, doc_meta)
        print(f"\n[audit] ✓ 语义复核简报已写入: {args.semantic_brief}")
        if args.offline:
            print("[audit] → 离线模式：语义简报已生成，可人工复核或留待后续处理")
        else:
            print("[audit] → 下一步：按 references/custom-audit-rules.md 对该简报做第二层语义复核")

    if args.output:
        payload = {
            "审核对象": {
                "文件": target["file"],
                "模板": target["template"],
                "机构类型": institution,
                "机构类型来源": inst_source,
                "启用规则组": enabled,
                **(doc_meta or {}),
            },
            "问题": issues,
            "统计": stats,
            "结论": verdict,
        }
        Path(args.output).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[audit] ✓ JSON 报告已写入: {args.output}")

    return 1 if stats["错误"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
