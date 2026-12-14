#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合同风险分析脚本（离线可用，无 LLM 依赖）。

对合同进行六维风险分析：
1. 条款缺失风险 - 必备条款是否齐全
2. 权利义务失衡 - 是否单方面加重一方责任
3. 法律合规风险 - 是否违反强制性法律规定
4. 财务风险 - 金额/付款/违约金是否合理
5. 履约风险 - 交付/验收/质保条款是否可执行
6. 争议风险 - 争议解决机制是否明确可行

用法:
  python contract_risk_analysis.py --input <合同.md|.txt|.json|.docx|.pdf>
  python contract_risk_analysis.py --input <合同.md> --output <report.json>
  python contract_risk_analysis.py --input <合同.md> --template <模板id>

输出: 风险分析报告 JSON 到 stdout 或指定文件
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR  # noqa: E402
from audit_contract import (  # noqa: E402
    ABOLISHED_LAWS,
    extract_arabic_amounts,
    extract_cn_amounts,
    extract_date_tokens,
    find_abolished_law_refs,
    penalty_percentages,
)

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    _s = sys.stdout
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError, OSError):
        pass

# 路径定义
ROOT = SKILL_DIR
TEMPLATES_DIR = ROOT / "templates"
RISK_PATTERNS_PATH = ROOT / "rules" / "contract-risk-patterns.json"

GOVERNING_LAW_RE = re.compile(
    r"适用[^。；\n]{0,14}(?:法律|法规|规定)|适用《[^》]+》|本合同适用|本协议适用"
)
# 质保/保修期限：必须落到具体时长，只写"提供质保"不算明确。
# "今年""每天"这类无前缀数词的年份/天数不算期限。
QW_PERIOD_RE = re.compile(r"[0-9一二三四五六七八九十半]+\s*(?:个?月|天|日|年)")


def load_json(path: Path) -> Any:
    """加载 JSON 文件。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, FileNotFoundError, UnicodeDecodeError):
        return {}


def find_template(template_id: str) -> dict | None:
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


# ============================================================================
# 风险分析维度
# ============================================================================


def analyze_missing_clauses(text: str, template: dict | None = None) -> dict:
    """分析条款缺失风险。"""
    required_clauses = {
        "标的条款": ["标的", "货物", "产品", "服务内容", "采购", "销售"],
        "价款条款": ["价款", "报酬", "金额", "费用", "价格"],
        "期限条款": ["期限", "日期", "期间", "有效期", "起始", "到期"],
        "违约条款": ["违约", "违约金", "赔偿", "损失"],
        "争议解决条款": ["争议", "仲裁", "诉讼", "管辖"],
        "签署栏": ["签字", "盖章", "签名", "签署"],
    }

    missing = []
    for clause_name, keywords in required_clauses.items():
        found = any(kw in text for kw in keywords)
        if not found:
            missing.append(clause_name)

    # 计算风险分数（0-100，越高风险越大）
    risk_score = len(missing) * 100 / len(required_clauses)

    return {
        "dimension": "条款缺失风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "missing_clauses": missing,
        "total_required": len(required_clauses),
        "found": len(required_clauses) - len(missing),
        "suggestion": "建议补充缺失的必备条款" if missing else "必备条款齐全",
    }


def analyze_imbalance(text: str) -> dict:
    """分析权利义务失衡风险。"""
    issues = []

    # 检查单方面免责/加重（更宽泛的模式，覆盖'承担一切责任'等常见措辞）
    imbalance_patterns = [
        # 甲方免责/加重乙方
        ("甲方不承担任何责任", "单方面免除甲方责任"),
        ("甲方不承担", "单方面免除甲方责任"),
        ("甲方概不负责", "单方面免除甲方责任"),
        ("免除甲方", "单方面免除甲方责任"),
        ("甲方有权随时", "单方面赋予甲方单方变更/终止权"),
        ("甲方承担一切责任", "单方面加重甲方责任"),
        # 乙方加重
        ("乙方自行承担", "单方面加重乙方责任"),
        ("乙方不得追究", "限制乙方追责权"),
        ("乙方放弃", "限制乙方权利"),
        ("乙方承担一切", "单方面加重乙方责任"),
        ("乙方承担全部", "单方面加重乙方责任"),
        ("乙方承担所有", "单方面加重乙方责任"),
        # 通用单方面加重（任一方）
        ("一方承担全部", "单方面加重一方责任"),
        ("一方承担一切", "单方面加重一方责任"),
        ("一切责任和风险", "单方面加重一方责任"),
        ("全部风险", "单方面加重一方责任"),
        ("承担全部损失", "单方面加重责任"),
        ("承担全部费用", "单方面加重责任"),
        ("承担所有费用", "单方面加重责任"),
        ("承担所有损失", "单方面加重责任"),
    ]

    # 同一个结论只记一次：模式表里 "甲方不承担任何责任" 和 "甲方不承担" 会同时
    # 命中同一句，重复计数会把风险分直接推高一档。
    seen_desc = set()
    for pattern, desc in imbalance_patterns:
        if pattern in text and desc not in seen_desc:
            seen_desc.add(desc)
            issues.append(desc)

    # 检查单方面违约责任：只看"违约"与甲/乙方同句出现。
    # 旧写法判断全文同时有"甲方"和"违约"，任何合同都满足，这条永远不触发。
    a_breach = b_breach = False
    for sent in re.split(r"[。；;\n]", text):
        if "违约" not in sent:
            continue
        if any(p in sent for p in ("甲方", "委托方", "买方", "出租方")):
            a_breach = True
        if any(p in sent for p in ("乙方", "受托方", "卖方", "承租方")):
            b_breach = True
    if a_breach and not b_breach:
        issues.append("违约责任仅约束甲方")
    elif b_breach and not a_breach:
        issues.append("违约责任仅约束乙方")

    # 检查单方面解除权
    if "甲方有权解除" in text and "乙方有权解除" not in text:
        issues.append("解除权仅赋予甲方")
    elif "乙方有权解除" in text and "甲方有权解除" not in text:
        issues.append("解除权仅赋予乙方")

    risk_score = min(len(issues) * 25, 100)

    return {
        "dimension": "权利义务失衡风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "issues": issues,
        "suggestion": "建议平衡双方权利义务" if issues else "权利义务基本平衡",
    }


def analyze_legal_compliance(text: str) -> dict:
    """分析法律合规风险。"""
    issues = []

    # 检查法律引用错误（与合同审核引擎共用同一张废止法律表和同一套命中逻辑：
    # 长名优先单次扫描，既不重复报，也不会因为"正文别处提到民法典"就放过过时引用）
    for wrong, hits in find_abolished_law_refs(text):
        issues.append(f"《{wrong}》已废止，应引用{ABOLISHED_LAWS[wrong]}（{hits} 处）")

    # 检查利率合规性
    if "利率" in text or "利息" in text:
        # 只取紧邻"利率/利息/年化/月息/日息/年息"语境的百分比，避免把全文
        # 任意百分比（如"合格率100%"）误判为利率超标
        rate_matches = re.findall(
            r'(?:利率|利息|年化|月息|日息|年息)[^%。\n]{0,12}?(\d+(?:\.\d+)?)\s*%', text)
        for rate in rate_matches:
            if float(rate) > 24:  # 年利率24%为司法保护上限
                issues.append(f"利率{rate}%可能超过法定上限")

    # 检查竞业限制
    if "竞业限制" in text:
        if "补偿" not in text and "补偿金" not in text:
            issues.append("竞业限制条款未约定经济补偿")

    # 检查试用期
    if "试用期" in text:
        if "劳动合同" in text or "劳动" in text:
            # 劳动合同试用期有法定上限
            pass

    risk_score = min(len(issues) * 20, 100)

    return {
        "dimension": "法律合规风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "issues": issues,
        "suggestion": "建议修正法律合规问题" if issues else "法律引用基本合规",
    }


def analyze_financial_risk(text: str) -> dict:
    """分析财务风险。"""
    issues = []

    # 大小写一致性：按金额数值比对，而不是数个数。
    # 旧写法 `len(阿拉伯) != len(大写)` 在"一个阿拉伯金额配多处大写"或
    # 反之时必然误报，而真正的不一致（500万 vs 伍佰元）反而抓不到。
    arabic_values = [v for v, _ in extract_arabic_amounts(text)]
    unmatched_cn = []
    for cn_num, cn_raw in extract_cn_amounts(text):
        if cn_num is None:
            unmatched_cn.append(f"{cn_raw}（无法解析）")
        elif arabic_values and not any(abs(cn_num - av) <= 0.01 for av in arabic_values):
            unmatched_cn.append(f"{cn_raw}（={cn_num:,.2f} 元）")
    if unmatched_cn:
        issues.append("金额大小写不一致：" + "、".join(unmatched_cn[:5]))

    # 检查币种
    if (arabic_values or unmatched_cn) and not re.search(
        r"人民币|美元|欧元|英镑|日元|港币|币种", text
    ):
        issues.append("金额未标注币种")

    # 检查违约金比例（与合同审核引擎共用取数口径：只认违约语境句子里的比例）
    for pct in penalty_percentages(text):
        issues.append(f"违约金比例{pct}%过高，建议不超过30%")

    # 检查付款条件
    if "预付款" in text or "预付" in text:
        if "担保" not in text and "保证" not in text and "抵押" not in text:
            issues.append("预付款未约定担保措施")

    # 检查发票条款
    if "含税" in text and "发票" not in text:
        issues.append("含税金额未约定发票开具")

    risk_score = min(len(issues) * 20, 100)

    return {
        "dimension": "财务风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "issues": issues,
        "suggestion": "建议完善财务相关条款" if issues else "财务条款基本合理",
    }


def analyze_performance_risk(text: str) -> dict:
    """分析履约风险。"""
    issues = []

    # 检查交付条款
    if "交付" in text or "交货" in text:
        vague_delivery = ["尽快", "适时", "在方便时", "视情况"]
        for vague in vague_delivery:
            if vague in text:
                issues.append(f"交付条款模糊：'{vague}'")

    # 检查验收标准
    if "验收" in text:
        vague_acceptance = ["符合要求", "满足需要", "达到预期", "甲方满意"]
        for vague in vague_acceptance:
            if vague in text:
                issues.append(f"验收标准模糊：'{vague}'")

    # 检查质保条款：只在质保/保修所在句子里找期限，全文扫 天/月/年 会被
    # "每天""今年"这类无关词绕过。
    if "质保" in text or "保修" in text:
        warranty_sents = [s for s in re.split(r"[。；;\n]", text)
                          if "质保" in s or "保修" in s]
        if warranty_sents and not any(QW_PERIOD_RE.search(s) for s in warranty_sents):
            issues.append("质保期限不明确")

    # 检查履行期限
    # 原先只认 `2024年12月31日`，用 ISO/斜杠/点号日期书写的合同会被误报
    # "履行期限不明确"，而 2月30日 这种非法日期反被当成有效期限。
    valid_dates = [t for t in extract_date_tokens(text) if t.get("valid")]
    if len(valid_dates) < 2 and "期限" not in text and "有效期" not in text:
        issues.append("履行期限不明确")

    risk_score = min(len(issues) * 20, 100)

    return {
        "dimension": "履约风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "issues": issues,
        "suggestion": "建议明确履约相关条款" if issues else "履约条款基本明确",
    }


def analyze_dispute_risk(text: str) -> dict:
    """分析争议风险。"""
    issues = []

    # 检查争议解决方式
    has_arbitration = "仲裁" in text
    has_litigation = "诉讼" in text or "法院" in text

    if not has_arbitration and not has_litigation:
        issues.append("未约定争议解决方式")

    # 检查仲裁条款
    if has_arbitration:
        # 检查仲裁机构是否明确
        valid_arbitration = [
            "中国国际经济贸易仲裁委员会",
            "北京仲裁委员会",
            "上海仲裁委员会",
            "深圳仲裁委员会",
            "广州仲裁委员会",
        ]
        has_valid = any(va in text for va in valid_arbitration)
        if not has_valid:
            issues.append("仲裁机构名称不明确")

    # 检查管辖法院
    if has_litigation:
        if "管辖法院" not in text and "人民法院" not in text:
            issues.append("管辖法院不明确")

    # 检查适用法律
    # 原先只看文本里有没有"法律"两个字，任何写了"违反法律""依法"的合同都算
    # 约定了适用法律，这条几乎不可能触发。改成找真正的法律适用表述。
    if not GOVERNING_LAW_RE.search(text):
        issues.append("未约定适用法律")

    risk_score = min(len(issues) * 25, 100)

    return {
        "dimension": "争议风险",
        "score": round(risk_score, 1),
        "level": "高" if risk_score > 50 else "中" if risk_score > 20 else "低",
        "issues": issues,
        "suggestion": "建议完善争议解决条款" if issues else "争议解决条款基本完善",
    }


# ============================================================================
# 综合风险分析
# ============================================================================


def analyze_contract_risk(text: str, template_id: str | None = None) -> dict:
    """执行综合风险分析。"""
    template = find_template(template_id) if template_id else None

    # 执行六维分析
    dimensions = {
        "missing_clauses": analyze_missing_clauses(text, template),
        "imbalance": analyze_imbalance(text),
        "legal_compliance": analyze_legal_compliance(text),
        "financial": analyze_financial_risk(text),
        "performance": analyze_performance_risk(text),
        "dispute": analyze_dispute_risk(text),
    }

    # 计算综合风险分数（加权平均）
    weights = {
        "missing_clauses": 0.25,
        "imbalance": 0.20,
        "legal_compliance": 0.20,
        "financial": 0.15,
        "performance": 0.10,
        "dispute": 0.10,
    }

    total_score = 0
    for dim_key, dim_data in dimensions.items():
        total_score += dim_data["score"] * weights[dim_key]

    # 确定总体风险等级
    if total_score > 60:
        overall_level = "高"
        overall_desc = "合同存在较高风险，建议重大修改后签署"
    elif total_score > 30:
        overall_level = "中"
        overall_desc = "合同存在一定风险，建议修改后签署"
    else:
        overall_level = "低"
        overall_desc = "合同风险较低，可考虑签署"

    # 收集所有问题
    all_issues = []
    for dim_data in dimensions.values():
        if "missing_clauses" in dim_data:
            all_issues.extend([f"缺失：{clause}" for clause in dim_data["missing_clauses"]])
        if "issues" in dim_data:
            all_issues.extend(dim_data["issues"])

    return {
        "analysis_time": datetime.now().isoformat(),
        "template_id": template_id,
        "overall_risk": {
            "score": round(total_score, 1),
            "level": overall_level,
            "description": overall_desc,
        },
        "dimensions": dimensions,
        "total_issues": len(all_issues),
        "all_issues": all_issues,
        "recommendations": [
            "仔细审查所有条款，确保理解每项权利义务",
            "对模糊条款要求明确具体化",
            "确保违约责任双向对等",
            "确认争议解决方式便利可行",
            "保留合同修改和协商的空间",
        ],
    }


# ============================================================================
# CLI
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="合同风险分析脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python contract_risk_analysis.py --input contract.md
  python contract_risk_analysis.py --input contract.docx --output report.json
  python contract_risk_analysis.py --input contract.pdf --template contract-procurement-standard
        """
    )

    parser.add_argument("--input", "-i", required=True, help="合同文件路径（.md/.txt/.json/.docx/.pdf）")
    parser.add_argument("--template", "-t", help="合同模板ID")
    parser.add_argument("--output", "-o", help="分析报告输出路径")

    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"错误：文件不存在 {input_path}", file=sys.stderr)
        sys.exit(2)

    # 读取文件
    try:
        if input_path.suffix == ".json":
            content = json.loads(input_path.read_text(encoding="utf-8"))
            text = json.dumps(content, ensure_ascii=False, indent=2)
        else:
            text = input_path.read_text(encoding="utf-8")
    except Exception as e:
        print(f"错误：读取文件失败 {e}", file=sys.stderr)
        sys.exit(2)

    # 执行分析
    report = analyze_contract_risk(text, args.template)

    # 输出报告
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"风险分析报告已保存：{output_path}", file=sys.stderr)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    # 打印摘要
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"合同风险分析摘要", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)
    print(f"总体风险分数：{report['overall_risk']['score']}", file=sys.stderr)
    print(f"风险等级：{report['overall_risk']['level']}", file=sys.stderr)
    print(f"问题总数：{report['total_issues']}", file=sys.stderr)
    print(f"\n各维度风险：", file=sys.stderr)
    for dim_key, dim_data in report['dimensions'].items():
        print(f"  {dim_data['dimension']}：{dim_data['score']} ({dim_data['level']})", file=sys.stderr)

    if report['all_issues']:
        print(f"\n主要问题：", file=sys.stderr)
        for issue in report['all_issues'][:5]:
            print(f"  - {issue}", file=sys.stderr)


if __name__ == "__main__":
    main()
