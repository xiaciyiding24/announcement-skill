#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""合同内容审核（确定性规则引擎，无 LLM 依赖）。

对 .md/.txt/.json/.docx/.pdf 合同做十组确定性检查：

1. 条款完整 COMP-C：必备条款缺失检查（标的/价款/期限/违约/争议解决等）
2. 主体信息 PARTY：甲乙方名称/地址/联系人/签章/法定代表人
3. 金额财务 AMT：大小写一致/币种/税率/付款节点/违约金比例
4. 日期期限 DATE-C：签约日/生效日/到期日/交货日/验收日逻辑
5. 违约责任 BREACH：违约金上限/赔偿范围/单方违约/解除权/救济措施
6. 风险条款 RISK：无限责任/单方免责/排他管辖/自动续约/竞业限制
7. 法律引用 LAW：法律名称/条款引用/仲裁机构名称/管辖法院
8. 措辞规范 WORD-C：歧义表述/口语化/模糊用词/矛盾条款/定义不一致
9. 格式规范 FMT-C：编号连续/签章位置/骑缝章/附件清单/页码
10. 自定义 USER-C：用户自定义合同规则

规则开关与配置见 rules/contract-audit-rules.json。
风险模式库见 rules/contract-risk-patterns.json。
敏感词库见 rules/contract-sensitive-words.json。

用法：
    python audit_contract.py --input <合同.md|.txt|.json|.docx|.pdf>
        [--template <模板id>] [--contract-type <合同类型>]
        [--data <data.json>]
        [--custom-rules <额外规则.json>] [--no-custom-rules]
        [--output <报告.json>] [--semantic-brief <简报.md>]
        [--llm local]  # 使用本地 LLM 进行语义复核

退出码：0 = 无错误级问题（可能有警告/建议），1 = 存在错误级问题，2 = 参数/文件错误。
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR, safe_name  # noqa: E402
import custom_rules as cr  # noqa: E402
import text_quality as tq  # noqa: E402

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    _s = sys.stdout
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError, OSError):
        pass

# 路径定义
ROOT = SKILL_DIR
TEMPLATES_DIR = ROOT / "templates"
RULES_DIR = ROOT / "rules"
CONTRACT_RULES_PATH = RULES_DIR / "contract-audit-rules.json"
RISK_PATTERNS_PATH = RULES_DIR / "contract-risk-patterns.json"
SENSITIVE_WORDS_PATH = RULES_DIR / "contract-sensitive-words.json"

# 严重程度
SEV_ERROR = "错误"
SEV_WARN = "警告"
SEV_INFO = "建议"
SEVERITIES = (SEV_ERROR, SEV_WARN, SEV_INFO)

# 规则库里的 risk_patterns.severity 档位 → 报告严重度
_RISK_SEVERITY_MAP = {"high": SEV_ERROR, "medium": SEV_WARN, "low": SEV_INFO}

# contract-risk-patterns.json 的模式 id → 规则目录里已有的编号。
# 解除权与违约金两项归口到 BREACH / AMT 组，避免同一问题在两个组各报一次。
_RISK_PATTERN_RULE_IDS = {
    "unlimited_liability": "RISK-001",
    "one_sided_exemption": "RISK-002",
    "exclusivity_clause": "RISK-003",
    "auto_renewal": "RISK-004",
    "ip_ownership_ambiguous": "RISK-006",
    "one_sided_confidentiality": "RISK-007",
    "vague_acceptance": "RISK-008",
    "dispute_resolution_unfavorable": "RISK-010",
    "no_termination_right": "BREACH-004",
    "illegal_penalty": "AMT-005",
}

# 规则组
G_COMP = "条款完整"
G_PARTY = "主体信息"
G_AMT = "金额财务"
G_DATE = "日期期限"
G_BREACH = "违约责任"
G_RISK = "风险条款"
G_LAW = "法律引用"
G_WORD = "措辞规范"
G_FMT = "格式规范"
G_USER = "自定义"

RULE_GROUPS = (G_COMP, G_PARTY, G_AMT, G_DATE, G_BREACH, G_RISK, G_LAW, G_WORD, G_FMT, G_USER)

# 判定"文末"时往前数的行数（签章区、落款日期通常在这里）
TAIL_LINES = 12

# 管辖法院的合格限定词：具体地名或法定连接点
COURT_QUALIFIER_RE = re.compile(
    r"[\u4e00-\u9fa5]{2,8}(?:市|区|县|省)|被告|原告|合同履行地|合同签订地|标的物|住所地|经常居所"
)

# 显式起止区间：自 X 起至 Y 止 / X 至 Y / 从 X 到 Y。只在这种结构上比较期限先后。
PERIOD_RANGE_RE = re.compile(
    r"(?:自|从)?\s*(\d{4}\s*(?:年|[-/.])\s*\d{1,2}\s*(?:月|[-/.])\s*\d{1,2}\s*(?:日|号)?)"
    r"\s*(?:起|开始)?"
    r"[^0-9]{0,24}?"
    r"(?:至|到|截止至|截至)\s*"
    r"(\d{4}\s*(?:年|[-/.])\s*\d{1,2}\s*(?:月|[-/.])\s*\d{1,2}\s*(?:日|号)?)"
)

# 金额大写映射
CN_DIGITS = {
    '零': 0, '壹': 1, '贰': 2, '叁': 3, '肆': 4,
    '伍': 5, '陆': 6, '柒': 7, '捌': 8, '玖': 9
}
CN_UNITS = {
    '拾': 10, '佰': 100, '仟': 1000, '万': 10000, '亿': 100000000
}


def make_issue(rule_id, severity, line, message, suggestion="", basis="",
               group="", semantic=False, context=""):
    """构造一条审核问题。"""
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


def load_json(path):
    """加载 JSON 文件，失败返回空字典。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, FileNotFoundError, UnicodeDecodeError, OSError):
        return {}


def line_of(text, needle):
    """把原文片段映射成 1-based 行号；找不到返回 0。"""
    if not needle:
        return 0
    idx = (text or "").find(needle)
    if idx < 0:
        return 0
    return (text or "").count("\n", 0, idx) + 1


def find_template(template_id):
    """查找合同模板。"""
    if not template_id:
        return None
    for p in sorted(TEMPLATES_DIR.glob("contracts-*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("template_id") == template_id:
                return d
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return None


def _extract_docx_text(docx_path):
    """从 .docx 文件提取纯文本。"""
    try:
        import docx
        doc = docx.Document(str(docx_path))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        # 也提取表格内容
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        paragraphs.append(cell.text.strip())
        return "\n".join(paragraphs)
    except ImportError:
        print("警告：python-docx 未安装，无法解析 .docx 文件", file=sys.stderr)
        return None
    except Exception as e:
        print(f"警告：解析 .docx 文件失败：{e}", file=sys.stderr)
        return None


def _extract_pdf_text(pdf_path):
    """从 .pdf 文件提取纯文本。"""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(pdf_path))
        text_parts = []
        for page in doc:
            text_parts.append(page.get_text())
        doc.close()
        return "\n".join(text_parts)
    except ImportError:
        # 尝试使用 pdfplumber
        try:
            import pdfplumber
            with pdfplumber.open(str(pdf_path)) as pdf:
                text_parts = []
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text_parts.append(page_text)
                return "\n".join(text_parts)
        except ImportError:
            print("警告：PyMuPDF 和 pdfplumber 均未安装，无法解析 .pdf 文件", file=sys.stderr)
            return None
        except Exception as e:
            print(f"警告：解析 .pdf 文件失败：{e}", file=sys.stderr)
            return None
    except Exception as e:
        print(f"警告：解析 .pdf 文件失败：{e}", file=sys.stderr)
        return None


def extract_amount_from_text(text):
    """从文本中提取第一个金额（元为单位），支持 万/亿 量级。"""
    amounts = extract_arabic_amounts(text)
    return amounts[0][0] if amounts else None


# 阿拉伯金额：数字必须以 元/万/万元/亿/亿元 结尾，且首位是数字（避免把 "，元" 当金额）
ARABIC_AMOUNT_RE = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|亿|万|元)')
_ARABIC_SCALE = {"元": 1, "万": 10000, "万元": 10000, "亿": 100000000, "亿元": 100000000}

# 大写金额：必须以真实数字/位权起头，否则光 "万元" 两个字就会被当成一笔大写金额
CN_AMOUNT_RE = re.compile(
    r'([壹贰叁肆伍陆柒捌玖拾佰仟][零壹贰叁肆伍陆柒捌玖拾佰仟万亿]*元'
    r'(?:[零壹贰叁肆伍陆柒捌玖][角分]){0,2}(?:整|正)?)'
)


def extract_arabic_amounts(text):
    """返回 [(元值, 原文片段)]，覆盖 500 / 500万 / 500万元 / 5亿元 等写法。"""
    out = []
    for m in ARABIC_AMOUNT_RE.finditer(text or ""):
        raw = m.group(1).replace(",", "")
        try:
            value = float(raw) * _ARABIC_SCALE[m.group(2)]
        except (ValueError, KeyError):
            continue
        out.append((round(value, 2), m.group(0)))
    return out


def extract_cn_amounts(text):
    """返回 [(数值或 None, 原文片段)]，None 表示无法解析的大写串。"""
    out = []
    for m in CN_AMOUNT_RE.finditer(text or ""):
        frag = m.group(1)
        out.append((cn_amount_to_number(frag), frag))
    return out


PENALTY_CONTEXT_RE = re.compile(r"违约金|滞纳金|赔偿金|罚款|罚息|逾期利息")
PENALTY_PCT_RE = re.compile(r'(\d+(?:\.\d+)?)\s*%')


def penalty_percentages(text, threshold=30.0):
    """返回超过 threshold 的违约金/滞纳金比例列表。

    只在含违约/滞纳/赔偿语境的句子内取百分比。全文扫描会把 "股权占比40%"、
    "尾款50%" 一律当违约金误报。AMT-005 与 RISK-PENL 共用本函数以保持口径一致。
    """
    out = []
    for sent in re.split(r"[。；;\n]", text or ""):
        if not PENALTY_CONTEXT_RE.search(sent):
            continue
        for pct in PENALTY_PCT_RE.findall(sent):
            try:
                if float(pct) > threshold:
                    out.append(pct)
            except ValueError:
                continue
    return out


def cn_amount_to_number(cn_str):
    """中文大写金额转数字（元为单位）。

    正确处理：
    - 叁仟万元 -> 30,000,000
    - 壹亿元 -> 100,000,000
    - 壹仟亿元 -> 100,000,000,000
    - 壹拾万亿元 -> 10,000,000,000,000
    - 壹亿贰仟叁佰肆拾伍万 -> 123,450,000
    - 叁佰万 -> 3,000,000

    解析模型：先识别'万亿'复合单位（'壹拾万亿元' = 10 × 1e12 = 1e13），
    剩余部分按 亿/万 切分为最多 3 段（亿前段、万前段、元前段），
    段内仅含 拾/佰/仟 + 数字字符（parse_segment），段间按单位换算并累加。
    """
    if not cn_str:
        return None

    def parse_segment(s):
        """解析一个段（不含万/亿）中的小节，返回数值。

        段内只含 拾/佰/仟 + 数字字符，按"千百十"位权累加。
        例：'叁佰肆拾伍' -> 345；'贰仟叁佰' -> 2300；'伍' -> 5；'拾' -> 10。
        """
        seg = 0
        cur = 0
        for ch in s:
            if ch in CN_DIGITS:
                seg += cur
                cur = CN_DIGITS[ch]
            elif ch in CN_UNITS:
                unit = CN_UNITS[ch]
                if unit >= 10000:
                    # 万/亿是段间分隔符，不应在段内出现；容错返回 -1 标记异常
                    return -1
                # 前导位权（拾万/佰元）没有前置数字时按 1 计：'拾' = 10，
                # 旧写法 cur(0) * unit 恒为 0，把 '拾万元整' 读成 1 万。
                cur = unit if cur == 0 else cur * unit
            else:
                continue
        seg += cur
        return seg

    total = 0.0
    working = cn_str

    # 角/分单独换算：'壹万贰仟伍佰元叁角整' 的 叁角 = 0.30。
    # 旧实现把角分当无效字符跳过，12,500.30 元的大写被读成 12,500， tolerance 兜不住。
    m_jiao = re.search(r'([壹贰叁肆伍陆柒捌玖])角', working)
    m_fen = re.search(r'([壹贰叁肆伍陆柒捌玖])分', working)
    if m_jiao:
        total += CN_DIGITS[m_jiao.group(1)] * 0.1
        working = working.replace(m_jiao.group(0), "")
    if m_fen:
        total += CN_DIGITS[m_fen.group(1)] * 0.01
        working = working.replace(m_fen.group(0), "")

    # 第一步：剥离'万亿'复合单位（最高量级单位，单独处理）
    # 形如 '壹拾万亿元' / '壹万亿元' / '壹仟万亿元'，剥离后剩余字符串不含'万亿'
    yi_pos = working.find('亿')
    if yi_pos > 0:
        # 检查'亿'之前是否有'万'，且该'万'与'亿'相邻
        # 万亿 compound 的判定：亿字符前紧邻万字符（即 yi_pos > 0 且 yi_pos-1 是'万'）
        if yi_pos > 0 and working[yi_pos - 1] == '万':
            # 找到万亿 compound，万之前的部分是 系数，× 1e12
            yi_prefix = working[:yi_pos - 1]  # 万之前的部分
            co_part = parse_segment(yi_prefix)
            if co_part < 0:
                return None
            total += (co_part if co_part > 0 else 1) * 100000000 * 10000  # 万亿 = 1e12
            working = working[yi_pos + 1:]  # 跳过万亿 compound
        else:
            # 普通亿单位
            yi_part = parse_segment(working[:yi_pos])
            if yi_part < 0:
                return None
            total += (yi_part if yi_part > 0 else 1) * 100000000
            working = working[yi_pos + 1:]

    # 第二步：处理剩余字符串中的万/元段
    wan_idx = working.find('万')
    if wan_idx >= 0:
        wan_part = parse_segment(working[:wan_idx])
        if wan_part < 0:
            return None
        total += (wan_part if wan_part > 0 else 1) * 10000
        tail = working[wan_idx + 1:]
        tail_part = parse_segment(tail)
        if tail_part < 0:
            return None
        total += tail_part
    else:
        seg = parse_segment(working)
        if seg < 0:
            return None
        total += seg

    return total if total > 0 else None


def extract_date_from_text(text):
    """从文本中提取日期。"""
    return tq.parse_date_loose(text or "")


def extract_date_tokens(text):
    """全量提取日期（行号、原文、是否合法日历日期、书写风格）。

    复用 text_quality 的日期引擎：它同时覆盖 2024年12月31日、2024-12-31、
    2024/12/31、2024.12.31 以及二〇二四年十二月三十一日，并把 2月30日 这类
    非法日期标成 valid=False 而不是吞掉。合同引擎原先只认两种写法，斜杠/点号
    日期的合同等于没有日期检查。
    """
    return tq.find_all_dates(text or "")


def find_all_dates(text):
    """从文本中提取所有有效日期，按时间先后排序。"""
    return sorted(t["date"] for t in extract_date_tokens(text)
                  if t.get("valid") and t.get("date"))


# ---------------------------------------------------------------------------
# 审核规则实现
# ---------------------------------------------------------------------------


def check_comp_c(text, lines, template=None):
    """检查条款完整性。"""
    issues = []
    text_lower = text.lower()

    # 必备条款检查
    required_clauses = {
        "标的": (["标的", "货物", "产品", "服务内容", "采购", "销售"], "COMP-C01"),
        "价款/报酬": (["价款", "报酬", "金额", "费用", "价格", "合同总金额"], "COMP-C02"),
        "履行期限": (["期限", "日期", "期间", "有效期", "起始", "到期"], "COMP-C03"),
        "违约责任": (["违约", "违约金", "赔偿", "损失"], "COMP-C04"),
        "争议解决": (["争议", "仲裁", "诉讼", "管辖", "法院"], "COMP-C05"),
        "签署栏": (["签字", "盖章", "签署", "甲方", "乙方"], "COMP-C06"),
    }

    for clause_name, (keywords, clause_rule_id) in required_clauses.items():
        found = any(kw in text for kw in keywords)
        if not found:
            # id 必须对应条款本身：旧写法按"第几条问题"编号，缺失顺序一变
            # COMP-C01 就会指向错误的条款，报告无法追溯。
            issues.append(make_issue(
                rule_id=clause_rule_id,
                severity=SEV_ERROR,
                line=0,
                message=f"必备条款缺失：{clause_name}",
                suggestion=f"合同应包含{clause_name}条款",
                basis="《民法典》第470条",
                group=G_COMP
            ))

    return issues


def check_party(text, lines, template=None):
    """检查主体信息完整性。"""
    issues = []

    # 检查甲方信息
    party_a_patterns = ["甲方", "委托方", "买方", "出借方", "用人单位"]
    has_party_a = any(p in text for p in party_a_patterns)
    if not has_party_a:
        issues.append(make_issue(
            rule_id="PARTY-001",
            severity=SEV_ERROR,
            line=0,
            message="甲方（委托方/买方）名称缺失",
            suggestion="合同应明确甲方名称",
            group=G_PARTY
        ))

    # 检查乙方信息
    party_b_patterns = ["乙方", "服务方", "卖方", "借款方", "劳动者"]
    has_party_b = any(p in text for p in party_b_patterns)
    if not has_party_b:
        issues.append(make_issue(
            rule_id="PARTY-002",
            severity=SEV_ERROR,
            line=0,
            message="乙方（服务方/卖方）名称缺失",
            suggestion="合同应明确乙方名称",
            group=G_PARTY
        ))

    # 检查签章位置
    signature_patterns = ["签字", "盖章", "签名", "签署"]
    has_signature = any(p in text for p in signature_patterns)
    if not has_signature:
        issues.append(make_issue(
            rule_id="PARTY-005",
            severity=SEV_WARN,
            line=0,
            message="签章位置缺失",
            suggestion="合同应预留签章位置",
            group=G_PARTY
        ))

    return issues


def check_amt(text, lines, template=None):
    """检查金额财务相关内容。"""
    issues = []

    # 大小写一致性：每个大写金额应能匹配到某个阿拉伯金额，否则视为不一致。
    # 阿拉伯侧必须识别 万元/亿元（旧正则只认 "...元"，500万元 整个看不见，
    # 于是既漏掉真实不一致，又把 "万元" 当大写金额误报）；
    # 大写侧要求以真实数字/位权起头，避免把单位词当成金额（旧实现对每个
    # "阿拉伯×大写"笛卡尔积逐一比对，≥2 个金额时必然自相矛盾误报）。
    arabic_values = [v for v, _ in extract_arabic_amounts(text)]
    for cn_num, cn_raw in extract_cn_amounts(text):
        if cn_num is None:
            # 归入 AMT-001（大小写一致）而不是 AMT-002：AMT-002 在规则库里是"币种未明确"
            issues.append(make_issue(
                rule_id="AMT-001",
                severity=SEV_WARN,
                line=0,
                message=f"大写金额无法解析，无法校验大小写一致：{cn_raw}",
                suggestion="请按规范书写大写金额（如 壹万贰仟伍佰元整）",
                group=G_AMT,
                context=f"命中文本：{cn_raw}"
            ))
            continue
        if not arabic_values:
            continue
        if not any(abs(cn_num - av) <= 0.01 for av in arabic_values):
            issues.append(make_issue(
                rule_id="AMT-001",
                severity=SEV_ERROR,
                line=0,
                message=f"金额大小写不一致：{cn_raw}（={cn_num:,.2f} 元）未匹配到任何阿拉伯数字金额",
                suggestion="请核对并统一金额大小写",
                group=G_AMT,
                context=f"命中文本：{cn_raw}"
            ))

    # AMT-002 币种未明确：出现金额但全文没有任何币种线索
    if (arabic_values or extract_cn_amounts(text)) and not re.search(
        r"人民币|美元|欧元|英镑|日元|港币|新台币|韩元|币种|结算货币", text
    ):
        issues.append(make_issue(
            rule_id="AMT-002",
            severity=SEV_INFO,
            line=0,
            message="合同出现金额但未标注币种",
            suggestion="建议在金额处注明币种（如 人民币、USD），避免结算争议",
            group=G_AMT
        ))

    # 检查税率
    if "含税" in text and "税率" not in text and "%" not in text:
        issues.append(make_issue(
            rule_id="AMT-003",
            severity=SEV_WARN,
            line=0,
            message="含税金额未明确税率",
            suggestion="建议明确约定税率",
            group=G_AMT
        ))

    # 检查违约金比例：只看出现违约/滞纳/赔偿语境的句子。
    # 旧实现对全文任意 >30% 报警，把 "股权占比40%"、"尾款50%" 一律当违约金误报。
    for pct in penalty_percentages(text):
        issues.append(make_issue(
            rule_id="AMT-005",
            # 违约金超过 30% 是可被请求酌减的实质法律风险（《民法典》第585条），
            # 按错误级处理：v1.2.0 由 RISK-PENL 报错误级，去重后不能降级成建议
            severity=SEV_ERROR,
            line=line_of(text, f"{pct}%"),
            message=f"违约金比例过高：{pct}%（超过法定上限30%）",
            suggestion="违约金比例建议不超过30%",
            group=G_AMT,
            context=f"违约金比例：{pct}%"
        ))

    return issues


def check_date_c(text, lines, template=None):
    """检查日期期限逻辑。"""
    issues = []

    # 检查签订日期
    sign_date_patterns = ["签订日期", "签约日期", "签署日期", "签字日期"]
    has_sign_date = any(p in text for p in sign_date_patterns)
    tokens = extract_date_tokens(text)
    dates = find_all_dates(text)

    if not has_sign_date:
        tail = [t for t in tokens if t["line"] >= max(1, len(lines) - TAIL_LINES)]
        if tail:
            # 定位到最后一个日期（落款位），而不是文末区间里碰到的第一个
            last = tail[-1]
            issues.append(make_issue(
                rule_id="DATE-C01",
                severity=SEV_WARN,
                line=last["line"],
                message="文末有日期但未标明签订日期",
                suggestion="建议写明『签订日期：YYYY年MM月DD日』",
                group=G_DATE,
                context=f"命中文本：{last['raw']}"
            ))
        else:
            issues.append(make_issue(
                rule_id="DATE-C01",
                severity=SEV_ERROR,
                line=0,
                message="签订日期缺失",
                suggestion="合同应明确签订日期",
                group=G_DATE
            ))

    # DATE-C09 日期不存在：2月30日、13月这类笔误原先被 except 直接吞掉
    for t in tokens:
        if not t["valid"]:
            issues.append(make_issue(
                rule_id="DATE-C09",
                severity=SEV_ERROR,
                line=t["line"],
                message=f"日期不存在：{t['raw']}",
                suggestion="请核对为有效日历日期",
                group=G_DATE,
                context=f"命中文本：{t['raw']}"
            ))

    # DATE-C04 期限逻辑错误：只在"自 X 起至 Y 止"这类显式区间上比较起止，
    # 不做全文首尾日期排序（多条独立义务各自的日期会互相倒挂，那是正常表述）。
    for sent in re.split(r"[。；;\n]", text):
        m = PERIOD_RANGE_RE.search(sent)
        if not m:
            continue
        d1 = tq.parse_date_loose(m.group(1))
        d2 = tq.parse_date_loose(m.group(2))
        if d1 and d2 and d2 < d1:
            issues.append(make_issue(
                rule_id="DATE-C04",
                severity=SEV_ERROR,
                line=line_of(text, m.group(0)),
                message=f"期限起止倒置：{m.group(1).strip()} 至 {m.group(2).strip()}",
                suggestion="到期日期应晚于起始日期",
                group=G_DATE,
                context=f"命中文本：{m.group(0)[:40]}"
            ))

    # DATE-C08 日期格式不统一：同一份合同混用两种以上书写风格
    styles = []
    for t in tokens:
        if t["style"] not in styles:
            styles.append(t["style"])
    if len(tokens) >= 2 and len(styles) >= 2:
        issues.append(make_issue(
            rule_id="DATE-C08",
            severity=SEV_INFO,
            line=0,
            message="日期书写格式不统一：" + "、".join(styles),
            suggestion="建议全合同统一日期格式（如统一 2024年1月1日）",
            group=G_DATE
        ))

    # 检查期限表述
    duration_patterns = ["有效期", "合同期限", "履行期限"]
    has_duration = any(p in text for p in duration_patterns)
    if not has_duration and not dates:
        issues.append(make_issue(
            rule_id="DATE-C03",
            severity=SEV_WARN,
            line=0,
            message="合同期限不明确",
            suggestion="建议明确合同起止日期或有效期",
            group=G_DATE
        ))

    return issues


def check_breach(text, lines, template=None):
    """检查违约责任条款。"""
    issues = []

    # 检查违约责任是否存在
    breach_patterns = ["违约", "违约金", "赔偿", "损失"]
    has_breach = any(p in text for p in breach_patterns)
    if not has_breach:
        issues.append(make_issue(
            rule_id="BREACH-001",
            severity=SEV_ERROR,
            line=0,
            message="违约责任条款缺失",
            suggestion="合同应约定违约责任",
            group=G_BREACH
        ))
        return issues

    # 检查违约金上限
    if "违约金" in text:
        limit_patterns = ["上限", "最高", "不超过", "不高于"]
        has_limit = any(p in text for p in limit_patterns)
        if not has_limit:
            issues.append(make_issue(
                rule_id="BREACH-001",
                severity=SEV_WARN,
                line=0,
                message="违约金未约定上限",
                suggestion="建议约定违约金上限，避免过高",
                group=G_BREACH
            ))

    # 检查单方面违约责任
    party_a_breach = "甲方" in text and "违约" in text
    party_b_breach = "乙方" in text and "违约" in text
    if party_a_breach and not party_b_breach:
        issues.append(make_issue(
            rule_id="BREACH-003",
            severity=SEV_WARN,
            line=0,
            message="违约责任仅约束甲方",
            suggestion="建议违约责任双向对等约定",
            group=G_BREACH
        ))
    elif party_b_breach and not party_a_breach:
        issues.append(make_issue(
            rule_id="BREACH-003",
            severity=SEV_WARN,
            line=0,
            message="违约责任仅约束乙方",
            suggestion="建议违约责任双向对等约定",
            group=G_BREACH
        ))

    return issues


def check_risk(text, lines, template=None):
    """检查风险条款（支持 pattern 匹配和 check_method 语义检查）。"""
    issues = []
    # 已有赔偿/责任上限约定时，『承担全部赔偿责任』等表述受上限约束。
    # 注意：『违约金总额不超过合同金额』只是违约金上限，不覆盖赔偿责任，不能豁免。
    liability_capped = bool(re.search(
        r"(?:赔偿|赔偿金|责任|损失赔偿)[^。；\n]{0,30}?(?:不超过|以)"
        r"[^。；\n]{0,20}?(?:合同(?:总)?(?:金额|价[款格])|合同金额)"
        r"|(?:赔偿|责任)(?:总额|上限|限额|最高限额)"
        r"|累计(?:赔偿|责任)?[^。；\n]{0,10}(?:不超过|上限)"
        r"|以[^。；\n]{0,15}(?:合同(?:总)?(?:金额|价[款格]))[^。；\n]{0,5}为限", text))

    # 加载风险模式库
    risk_patterns = load_json(RISK_PATTERNS_PATH)
    patterns = risk_patterns.get("risk_patterns", [])

    for pattern in patterns:
        if not isinstance(pattern, dict):
            continue
        pattern_id = pattern.get("id", "")
        pattern_name = pattern.get("name", "")
        # 显式三档映射：旧写法 `medium→警告 否则 错误` 把 severity=low 的模式
        # （如"包括但不限于"这类普遍存在的不可抗力表述）升级成错误，直接翻转退出码。
        severity = _RISK_SEVERITY_MAP.get(pattern.get("severity"), SEV_WARN)
        suggestion = pattern.get("suggestion", "")
        check_method = pattern.get("check_method", "")
        # 报告里用规则目录登记的编号（RISK-001 这种），而不是把模式英文名拼进
        # 编号：RISK-VAGUE_DELIVERY 这类 id 在规则目录里查不到，用户和后续统计
        # 都对不上。目录里没有对应项的模式才回退到 RISK-<模式id>。
        rule_id = _RISK_PATTERN_RULE_IDS.get(pattern_id) or \
            f"RISK-{safe_name(pattern_id, fallback='PATTERN').upper()}"

        # 方式1：基于 patterns 列表的文本匹配
        pattern_texts = pattern.get("patterns", [])
        matched = False
        for pt in pattern_texts:
            if pt and pt in text:
                sev_eff, msg = severity, f"风险条款识别：{pattern_name}"
                if pattern_id == "unlimited_liability" and liability_capped:
                    sev_eff = SEV_INFO
                    msg += "（合同已约定责任上限，请人工确认上限能否覆盖该表述）"
                issues.append(make_issue(
                    rule_id=rule_id,
                    severity=sev_eff,
                    line=line_of(text, pt),
                    message=msg,
                    suggestion=suggestion,
                    group=G_RISK,
                    context=f"命中文本：{pt}"
                ))
                matched = True
                break

        if matched:
            continue

        # 方式2：基于 check_method 的语义检查
        if check_method == "检查合同是否包含终止/解除条款":
            # 检查是否缺少解除权条款
            termination_keywords = ["解除", "终止", "撤销", "取消"]
            has_termination = any(kw in text for kw in termination_keywords)
            if not has_termination:
                issues.append(make_issue(
                    # 解除权缺失在规则库里登记为 BREACH-004，不在 RISK 组另造编号
                    rule_id="BREACH-004",
                    severity=SEV_WARN,
                    line=0,
                    message="缺少解除/终止条款",
                    suggestion=suggestion,
                    group=G_BREACH
                ))

        elif check_method == "检查违约金比例是否超过合同金额的30%":
            # 已由 AMT-005（金额财务组）覆盖，取数口径完全一致，这里不再重复报，
            # 否则同一个比例会在两个组各出现一次。
            continue

        elif check_method == "检查合同是否明确约定知识产权归属":
            # 检查知识产权归属是否明确
            ip_keywords = ["知识产权", "著作权", "专利权", "商标权", "版权"]
            has_ip = any(kw in text for kw in ip_keywords)
            if has_ip:
                ownership_keywords = ["归甲方所有", "归乙方所有", "归委托方", "归受托方",
                                      "归双方共有", "共同所有", "归属"]
                has_ownership = any(kw in text for kw in ownership_keywords)
                if not has_ownership:
                    issues.append(make_issue(
                        rule_id="RISK-006",
                        severity=SEV_WARN,
                        line=0,
                        message="知识产权归属不明确",
                        suggestion=suggestion,
                        group=G_RISK
                    ))

    return issues


# 已废止法律 → 现行依据。《民法典》2021-01-01 施行时同步废止九部民事法律，
# 经济合同法/涉外经济合同法废止更早。合同审核与风险分析共用这一张表，
# 避免两个引擎对"什么算过时引用"判断不一致。
ABOLISHED_LAWS = {
    "涉外经济合同法": "《中华人民共和国民法典》合同编",
    "经济合同法": "《中华人民共和国民法典》合同编",
    "合同法": "《中华人民共和国民法典》合同编",
    "民法总则": "《中华人民共和国民法典》总则编",
    "民法通则": "《中华人民共和国民法典》总则编",
    "物权法": "《中华人民共和国民法典》物权编",
    "担保法": "《中华人民共和国民法典》",
    "侵权责任法": "《中华人民共和国民法典》侵权责任编",
    "婚姻法": "《中华人民共和国民法典》婚姻家庭编",
    "继承法": "《中华人民共和国民法典》继承编",
    "收养法": "《中华人民共和国民法典》婚姻家庭编",
}


def find_abolished_law_refs(text):
    """返回 [(已废止法律名, 出现次数)]，按名称长度降序。

    用"长名优先"的单次alternation扫描：《涉外经济合同法》只会算一次长名命中，
    而正文里另写的《合同法》仍会被单独统计。旧写法用 str.replace 逐层消费子串，
    会把两种引用塌成一条，丢掉真实问题。
    """
    if not text:
        return []
    rx = re.compile("|".join(sorted((re.escape(n) for n in ABOLISHED_LAWS),
                                    key=len, reverse=True)))
    counts: dict = {}
    for m in rx.finditer(text):
        counts[m.group(0)] = counts.get(m.group(0), 0) + 1
    return sorted(counts.items(), key=lambda kv: len(kv[0]), reverse=True)


def check_law(text, lines, template=None):
    """检查法律引用。"""
    issues = []

    # 注意：不能用"正文别处出现了民法典"当作豁免条件——新旧法并存恰恰最需要提示。
    for wrong, hits in find_abolished_law_refs(text):
        issues.append(make_issue(
            rule_id="LAW-005",
            severity=SEV_WARN,
            line=line_of(text, wrong),
            message=f"法律引用过时：引用了《{wrong}》（共 {hits} 处）",
            suggestion=f"应引用{ABOLISHED_LAWS[wrong]}",
            group=G_LAW,
            context=f"引用：《{wrong}》"
        ))

    # LAW-001 法律名称错误：我国没有名为《民法》的单行法
    if re.search(r"《\s*民法\s*》", text or ""):
        issues.append(make_issue(
            rule_id="LAW-001",
            severity=SEV_WARN,
            line=0,
            message="法律名称不准确：《民法》并非现行法律名称",
            suggestion="应写全称《中华人民共和国民法典》",
            group=G_LAW,
            context="引用：《民法》"
        ))

    # 检查仲裁机构名称
    if "仲裁" in (text or ""):
        # 常见的仲裁机构名称
        valid_arbitration = [
            "中国国际经济贸易仲裁委员会",
            "北京仲裁委员会",
            "上海仲裁委员会",
            "深圳仲裁委员会",
            "广州仲裁委员会",
            "仲裁委员会"
        ]
        has_valid = any(va in text for va in valid_arbitration)
        if not has_valid:
            issues.append(make_issue(
                rule_id="LAW-003",
                severity=SEV_WARN,
                line=0,
                message="仲裁机构名称不明确",
                suggestion="建议明确约定具体的仲裁委员会名称",
                group=G_LAW
            ))

    # LAW-004 管辖法院不明确：出现"……人民法院"却没有任何地域或法定连接点。
    # 限定词只看"某地/被告住所地"这类，不用"前缀非空"判断——"争议由人民法院
    # 管辖"的前缀非空却仍然是空约定。
    if re.search(r"管辖|诉讼|起诉|受理", text or ""):
        for m in re.finditer(r"([\u4e00-\u9fa5]{0,12}?)人民法院", text or ""):
            if COURT_QUALIFIER_RE.search(m.group(1)):
                continue
            issues.append(make_issue(
                rule_id="LAW-004",
                severity=SEV_INFO,
                line=line_of(text, m.group(0)),
                message="管辖法院约定不明确",
                suggestion="建议写明具体法院或法定连接点（如 被告住所地、合同履行地人民法院）",
                group=G_LAW,
                context=m.group(0)
            ))
            break

    return issues


def _free_is_warranty_only(text: str) -> bool:
    """『免费维修/更换/保修』是正常质保承诺，不是零价格交易风险。"""
    warranty = re.compile(
        r"(?:维修|更换|保修|保养|安装|培训|配送|上门|解答|咨询|指导|"
        r"提供(?:技术)?支持|升级)")
    for m in re.finditer("免费", text):
        if not warranty.match(text, m.end()):
            return False
    return True


def check_word_c(text, lines, template=None):
    """检查措辞规范（加载全部 6 组敏感词）。"""
    issues = []

    # 加载敏感词库
    sensitive_words = load_json(SENSITIVE_WORDS_PATH)
    groups = sensitive_words.get("groups", {})

    # 定义各词组的严重程度映射
    severity_map = {
        "legal_risk": SEV_ERROR,       # 法律风险：高
        "financial_risk": SEV_ERROR,   # 财务风险：高
        "liability_risk": SEV_WARN,    # 责任风险：中
        "sensitive_info": SEV_WARN,    # 敏感信息：中
        "vague_terms": SEV_INFO,       # 模糊表述：低
        "absolute_terms": SEV_INFO,    # 绝对化表述：低
    }

    # 定义各词组的规则 ID 映射
    rule_id_map = {
        "legal_risk": "WORD-C09",
        "financial_risk": "WORD-C10",
        "liability_risk": "WORD-C11",
        "sensitive_info": "WORD-C12",
        "vague_terms": "WORD-C03",
        "absolute_terms": "WORD-C01",
    }

    # 定义各词组的提示信息映射
    message_map = {
        "legal_risk": "法律风险词",
        "financial_risk": "财务风险词",
        "liability_risk": "责任风险词",
        "sensitive_info": "敏感信息词",
        "vague_terms": "模糊用词",
        "absolute_terms": "绝对化表述",
    }

    # 遍历所有词组进行检查
    for group_name, group_data in groups.items():
        words = group_data.get("words", [])
        severity = severity_map.get(group_name, SEV_INFO)
        rule_id = rule_id_map.get(group_name, "WORD-C03")
        message_prefix = message_map.get(group_name, "命中词")

        for word in words:
            if word in text:
                if group_name == "financial_risk" and word == "免费" \
                        and _free_is_warranty_only(text):
                    continue
                issues.append(make_issue(
                    rule_id=rule_id,
                    severity=severity,
                    line=0,
                    message=f"{message_prefix}：'{word}'",
                    suggestion=group_data.get("description", "请检查相关表述"),
                    group=G_WORD,
                    context=f"命中词：{word}"
                ))

    # 检查错别字（常见合同错别字）
    # 注：'定金'与'订金'是两个不同的法律概念（定金罚则 vs 预付款），不作错别字处理
    typos = {
        "签定": "签订",
        "帐户": "账户",
        "帐号": "账号",
        "其它": "其他",
        "想像": "想象",
    }
    for wrong, correct in typos.items():
        if wrong in text:
            issues.append(make_issue(
                rule_id="WORD-C07",
                severity=SEV_INFO,
                line=0,
                message=f"疑似错别字：'{wrong}'，应为'{correct}'",
                suggestion=f"建议修改为'{correct}'",
                group=G_WORD
            ))

    return issues


def check_fmt_c(text, lines, template=None):
    """检查格式规范。"""
    issues = []

    # 检查条款编号连续性
    clause_numbers = re.findall(r'(\d+)\.\s', text)
    if clause_numbers:
        numbers = [int(n) for n in clause_numbers]
        for i in range(len(numbers)-1):
            if numbers[i+1] - numbers[i] > 1:
                issues.append(make_issue(
                    rule_id="FMT-C01",
                    severity=SEV_INFO,
                    line=0,
                    message=f"条款编号不连续：{numbers[i]} -> {numbers[i+1]}",
                    suggestion="建议检查条款编号是否连续",
                    group=G_FMT
                ))
                break

    # 检查是否有页码（多页合同）
    lines_count = len(lines)
    if lines_count > 50:  # 超过50行可能是多页
        page_patterns = ["页码", "第.*页", "page"]
        has_page = any(re.search(p, text) for p in page_patterns)
        if not has_page:
            issues.append(make_issue(
                rule_id="FMT-C05",
                severity=SEV_INFO,
                line=0,
                message="多页合同未标注页码",
                suggestion="建议添加页码标注",
                group=G_FMT
            ))

    return issues


def check_user_c(text, lines, custom_rules=None, template=None, contract_type=None):
    """检查自定义规则。

    求值交给共享模块 custom_rules：合同引擎原先只认 forbidden_keyword /
    required_keyword 两种类型，且只读 `pattern` 字段，而规则库与文档约定的是
    `keywords` 数组——于是随包自带的关键词规则在合同审核里全部静默失效。
    """
    if isinstance(custom_rules, dict):
        rules = custom_rules.get("rules") or []
    elif isinstance(custom_rules, list):
        rules = custom_rules
    else:
        rules = []
    if not rules:
        return []

    institution = (template or {}).get("institution_type") or contract_type or ""
    template_id = (template or {}).get("template_id") or ""
    return cr.evaluate_rules(
        rules, lines, title="", institution=institution,
        template_id=template_id, report_unknown_scope=True)


# ---------------------------------------------------------------------------
# 语义复核简报生成
# ---------------------------------------------------------------------------


def generate_semantic_brief(issues, text, template=None):
    """生成语义复核简报。"""
    semantic_issues = [i for i in issues if i.get("semantic")]
    if not semantic_issues:
        return None

    brief = "# 合同语义复核简报\n\n"
    brief += f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    brief += "## 需要语义复核的问题\n\n"

    for issue in semantic_issues:
        brief += f"### {issue['rule_id']}: {issue['message']}\n"
        brief += f"- 严重程度：{issue['severity']}\n"
        brief += f"- 建议：{issue.get('suggestion', '')}\n"
        if issue.get('context'):
            brief += f"- 上下文：{issue['context']}\n"
        brief += "\n"

    brief += "## 复核指引\n\n"
    brief += "请使用本地 LLM 或人工复核以下问题：\n"
    brief += "1. 合同条款是否存在语义歧义\n"
    brief += "2. 条款之间是否存在逻辑矛盾\n"
    brief += "3. 是否存在遗漏的重要条款\n"
    brief += "4. 合同整体是否公平合理\n"

    return brief


# ---------------------------------------------------------------------------
# 主审核函数
# ---------------------------------------------------------------------------

_CTX_PREFIXES = ("命中文本：", "命中词：", "引用：", "违约金比例：", "命中：")
_QUOTED_RE = re.compile(r"[『《“\"'』》”]\s*([^『》《“”\"']{2,40}?)\s*[』》“”\"']")
# 只有这些组的问题需要人 / LLM 复核：确定性规则能发现"症状"，是否真的缺失或
# 构成风险要靠语义判断。算术类（金额大小写、期限先后）不列入。
_SEMANTIC_GROUPS = (G_COMP, G_RISK, G_WORD, G_BREACH, G_USER)

# 规则配置里的组名 → 报告里的组名
_RULE_GROUP_KEYS = {
    "COMP-C": G_COMP, "PARTY": G_PARTY, "AMT": G_AMT, "DATE-C": G_DATE,
    "BREACH": G_BREACH, "RISK": G_RISK, "LAW": G_LAW, "WORD-C": G_WORD,
    "FMT-C": G_FMT, "USER-C": G_USER,
}


def load_rule_switches():
    """读取 rules/contract-audit-rules.json，返回 (停用组名, 停用规则 id)。

    这份配置原先定义了分组开关，但代码从没加载过它，用户把某个组的 enabled
    改成 false 也不会生效。
    """
    cfg = load_json(CONTRACT_RULES_PATH)
    disabled_groups, disabled_rules = set(), set()
    for key, group in cfg.get("rule_groups", {}).items():
        if not isinstance(group, dict):
            continue
        label = _RULE_GROUP_KEYS.get(key, key)
        if group.get("enabled") is False:
            disabled_groups.add(label)
        for rule in group.get("rules", []) or []:
            if isinstance(rule, dict) and rule.get("enabled") is False:
                disabled_rules.add(str(rule.get("id", "")))
    disabled_rules.discard("")
    return disabled_groups, disabled_rules


def apply_rule_switches(issues, disabled_groups, disabled_rules):
    if not disabled_groups and not disabled_rules:
        return issues
    return [i for i in issues
            if i.get("group") not in disabled_groups
            and i.get("rule_id") not in disabled_rules]


def _issue_needle(issue, text):
    """从 context / message 里取出可用于定位行号的原文片段。"""
    for src in (issue.get("context", ""), issue.get("message", "")):
        if not src:
            continue
        s = src
        for p in _CTX_PREFIXES:
            if s.startswith(p):
                s = s[len(p):]
                break
        s = s.strip("《》\"' ")
        if len(s) >= 2 and s in text:
            return s
        m = _QUOTED_RE.search(src)
        if m and m.group(1) in text:
            return m.group(1)
    return None


def finalize_issues(issues, text):
    """统一收尾：回填行号、规范严重度、去掉重复报告、标记需语义复核的条目。

    各检查函数过去一律写 line=0，报告给不出位置，用户只能自己全文找问题。
    """
    out = []
    seen = set()

    for issue in issues:
        it = dict(issue)
        if it.get("severity") not in SEVERITIES:
            it["severity"] = SEV_WARN
        if not it.get("line"):
            needle = _issue_needle(it, text)
            it["line"] = line_of(text, needle) if needle else 0
        if it.get("group") in _SEMANTIC_GROUPS:
            it["semantic"] = True
        key = (it.get("rule_id"), it.get("message"), it.get("line"))
        if key in seen:
            continue
        seen.add(key)
        out.append(it)

    return out


def _read_input_text(input_path):
    """读取合同文本，兼容 UTF-8 / UTF-16 / GBK（GB18030）。

    旧实现硬写 encoding='utf-8'，记事本另存为 ANSI 的合同直接读失败并退出 2。
    """
    raw = Path(input_path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def audit_contract(input_path, template_id=None, contract_type=None,
                   data_path=None, custom_rules_path=None, no_custom_rules=False,
                   output_path=None, semantic_brief_path=None, llm_mode=None):
    """执行合同审核。"""
    input_path = Path(input_path)
    if not input_path.exists():
        print(f"错误：文件不存在 {input_path}", file=sys.stderr)
        return 2

    # 读取文件内容（支持 .md/.txt/.json/.docx/.pdf）
    try:
        if input_path.suffix == '.json':
            content = json.loads(_read_input_text(input_path))
            text = json.dumps(content, ensure_ascii=False, indent=2)
        elif input_path.suffix == '.docx':
            text = _extract_docx_text(input_path)
            if not text:
                print("错误：无法从 docx 文件提取文本", file=sys.stderr)
                return 2
        elif input_path.suffix == '.pdf':
            text = _extract_pdf_text(input_path)
            if not text:
                print("错误：无法从 PDF 文件提取文本", file=sys.stderr)
                return 2
        else:
            text = _read_input_text(input_path)
    except Exception as e:
        print(f"错误：读取文件失败 {e}", file=sys.stderr)
        return 2

    lines = text.splitlines()

    # 加载模板
    template = find_template(template_id)
    if template_id and template is None:
        print(f"警告：未找到模板 {template_id}，按通用规则审核", file=sys.stderr)

    # 加载自定义规则（显式指定的文件必须存在且可用，否则用户会以为规则生效了）
    custom_rules = []
    if not no_custom_rules:
        rules_path = Path(custom_rules_path) if custom_rules_path else (RULES_DIR / "custom-rules.json")
        if custom_rules_path and not rules_path.exists():
            print(f"错误：自定义规则文件不存在 {rules_path}", file=sys.stderr)
            return 2
        custom_rules = cr.load_rules(rules_path)
        if custom_rules_path and not custom_rules:
            print(f"警告：自定义规则文件没有可用规则 {rules_path}", file=sys.stderr)

    # 执行所有检查
    all_issues = []
    all_issues.extend(check_comp_c(text, lines, template))
    all_issues.extend(check_party(text, lines, template))
    all_issues.extend(check_amt(text, lines, template))
    all_issues.extend(check_date_c(text, lines, template))
    all_issues.extend(check_breach(text, lines, template))
    all_issues.extend(check_risk(text, lines, template))
    all_issues.extend(check_law(text, lines, template))
    all_issues.extend(check_word_c(text, lines, template))
    all_issues.extend(check_fmt_c(text, lines, template))
    all_issues.extend(check_user_c(text, lines, custom_rules,
                                   template=template, contract_type=contract_type))
    disabled_groups, disabled_rules = load_rule_switches()
    all_issues = apply_rule_switches(all_issues, disabled_groups, disabled_rules)
    all_issues = finalize_issues(all_issues, text)
    # 按严重度优先、其次行号排序：原先按检查组顺序输出，前 10 条容易被"建议"
    # 占满，真正的错误看不到。
    all_issues.sort(key=lambda i: (SEVERITIES.index(i["severity"]),
                                   i["line"] if i["line"] else 10 ** 9))

    # 统计结果
    error_count = sum(1 for i in all_issues if i['severity'] == SEV_ERROR)
    warn_count = sum(1 for i in all_issues if i['severity'] == SEV_WARN)
    info_count = sum(1 for i in all_issues if i['severity'] == SEV_INFO)

    # 生成报告
    report = {
        "input_file": str(input_path),
        "template_id": template_id,
        "contract_type": contract_type,
        "audit_time": datetime.now().isoformat(),
        "summary": {
            "total": len(all_issues),
            "errors": error_count,
            "warnings": warn_count,
            "info": info_count
        },
        "by_group": {g: sum(1 for i in all_issues if i.get("group") == g)
                     for g in RULE_GROUPS},
        "issues": all_issues
    }

    # 输出报告
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f"审核报告已保存：{output_path}")

    # 生成语义复核简报
    if llm_mode and not semantic_brief_path:
        # 本技能不内置模型推理依赖，--llm 不做本地调用；把简报默认落到输入文件旁，
        # 由智能体或人工按简报逐条复核，避免"参数传了却什么都没发生"。
        semantic_brief_path = str(input_path.parent / (input_path.name + ".brief.md"))
        print(f"提示：--llm {llm_mode} 不在本地做模型调用，已改为输出复核简报："
              f"{semantic_brief_path}", file=sys.stderr)

    if semantic_brief_path:
        brief = generate_semantic_brief(all_issues, text, template)
        if brief:
            brief_path = Path(semantic_brief_path)
            brief_path.parent.mkdir(parents=True, exist_ok=True)
            brief_path.write_text(brief, encoding='utf-8')
            print(f"语义复核简报已保存：{brief_path}")
        else:
            print("无需语义复核")

    # 打印摘要
    print(f"\n审核完成：{input_path}")
    print(f"  错误：{error_count}")
    print(f"  警告：{warn_count}")
    print(f"  建议：{info_count}")

    if all_issues:
        print("\n主要问题：")
        for issue in all_issues[:10]:  # 只显示前10个
            loc = f"（第 {issue['line']} 行）" if issue.get("line") else ""
            print(f"  [{issue['severity']}] {issue.get('rule_id', '')} "
                  f"{issue['message']}{loc}")

    # 返回退出码
    return 1 if error_count > 0 else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="合同内容审核（确定性规则引擎）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python audit_contract.py --input contract.md
  python audit_contract.py --input contract.docx --template contract-procurement-standard
  python audit_contract.py --input contract.pdf --output report.json --semantic-brief brief.md
        """
    )

    parser.add_argument("--input", "-i", required=True, help="合同文件路径（.md/.txt/.json/.docx/.pdf）")
    parser.add_argument("--template", "-t", help="合同模板ID")
    parser.add_argument("--contract-type", "-ct", help="合同类型")
    parser.add_argument("--data", "-d", help="合同数据JSON文件")
    parser.add_argument("--custom-rules", "-cr", help="自定义规则JSON文件")
    parser.add_argument("--no-custom-rules", action="store_true", help="不使用自定义规则")
    parser.add_argument("--output", "-o", help="审核报告输出路径")
    parser.add_argument("--semantic-brief", "-sb", help="语义复核简报输出路径")
    parser.add_argument("--llm", choices=["local"], help="使用本地LLM进行语义复核")

    args = parser.parse_args()

    result = audit_contract(
        input_path=args.input,
        template_id=args.template,
        contract_type=args.contract_type,
        data_path=args.data,
        custom_rules_path=args.custom_rules,
        no_custom_rules=args.no_custom_rules,
        output_path=args.output,
        semantic_brief_path=args.semantic_brief,
        llm_mode=args.llm
    )

    sys.exit(result)


if __name__ == "__main__":
    main()
