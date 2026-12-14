#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""对话式合同生成脚本（离线可用，无 LLM 依赖）。

三种使用模式：

1. CLI 交互式：
   python chat_generate_contract.py --template <id>
   逐项询问合同字段，用户自然语言回答，自动提取结构化数据。

2. API 模式（从对话记录提取）：
   python chat_generate_contract.py --conversation <dialog.json> --output <output.md>
   读取对话记录 JSON，提取字段并生成合同 Markdown。

3. 数据直出模式：
   python chat_generate_contract.py --template <id> --data <data.json> --output <output.md>
   直接用已有数据生成合同预览。

字段提取逻辑：
- 日期：YYYY年M月D日 / YYYY-MM-DD / 中文数字日期
- 金额：\d+万元 / \d+亿元 / 大写金额
- 百分比：\d+%
- 公司名：XX股份有限公司 / XX有限公司 / XX集团
- 地址：XX省XX市XX区XX路XX号
- 电话：手机/座机格式
- 身份证号：18位
- 枚举：匹配模板 options 列表
- 数字：纯数字
- 文本：其他

用法:
  python chat_generate_contract.py --template contract-procurement-standard
  python chat_generate_contract.py --conversation dialog.json --output contract.md
  python chat_generate_contract.py --template contract-procurement-standard --data data.json --output preview.md
  python chat_generate_contract.py --list-templates
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _paths import SKILL_DIR  # noqa: E402

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    _s = sys.stdout
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError, OSError):
        pass

TEMPLATES_DIR = SKILL_DIR / "templates"
PRESETS_DIR = SKILL_DIR / "presets"


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def find_template(template_id: str) -> dict | None:
    """查找合同模板（文件名直查 + template_id 字段扫描）。"""
    for p in sorted(TEMPLATES_DIR.glob("contracts-*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("template_id") == template_id:
                return d
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return None


def list_templates(contract_type: str | None = None) -> list[dict]:
    """列出所有合同模板。"""
    templates = []
    for p in sorted(TEMPLATES_DIR.glob("contracts-*.json")):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        ctype = d.get("contract_type", "")
        if contract_type and contract_type not in ctype:
            continue
        templates.append({
            "template_id": d.get("template_id", p.stem),
            "name_cn": d.get("name_cn", ""),
            "contract_type": ctype,
            "fields_count": len(d.get("fields", [])),
            "description": d.get("description", ""),
        })
    return templates


# ---------------------------------------------------------------------------
# 自然语言字段提取
# ---------------------------------------------------------------------------

# 日期
_DATE_CN_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_DATE_ISO_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")

# 金额
_AMOUNT_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*(万元|亿元|元)")

# 百分比
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")

# 公司名
_COMPANY_RE = re.compile(
    r"([一-鿿][一-鿿\w（）()]{0,30}?"
    r"(?:股份有限公司|有限责任公司|有限公司|集团有限公司|集团|银行股份有限公司|银行|"
    r"证券股份有限公司|证券|基金管理有限公司|保险股份有限公司|信托有限公司))"
)

# 公司名左侧常见语境词（当事人标签/系动词/介词）。re.search 会从最早的汉字起
# 吞入前导文字（如"甲方是XX有限公司"），提取时须剥离这些高置信度虚词，
# 只保留真正的公司名；不动字号本身（如"华是科技"不会被误伤）。
_COMPANY_LEAD_NOISE = re.compile(
    r"^(?:甲方|乙方|丙方|丁方|双方|各方|一方|供方|需方|买方|卖方"
    r"|委托方|受托方|出借人|借款人|发包人|承包人|出租方|承租方)?"
    r"[：:，,、\s]*(?:是|为|由|即|系|称|乃)?[：:，,、\s]*"
)

# 地址
_ADDRESS_RE = re.compile(
    r"([一-鿿]{2,}(?:省|市|区|县|镇|乡|街道|路|号|楼|室|大厦|小区)[一-鿿\w\d\-]*)"
)

# 电话
_PHONE_RE = re.compile(r"(1[3-9]\d{9}|0\d{2,3}-?\d{7,8})")

# 身份证号
_ID_NUMBER_RE = re.compile(r"(\d{17}[\dXx])")

# 数字
_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)")

# 日期范围
_DATE_RANGE_RE = re.compile(
    r"(\d{4}[-年]\d{1,2}[-月]\d{1,2}日?)\s*(?:至|到|[-—])\s*(\d{4}[-年]\d{1,2}[-月]\d{1,2}日?)"
)


def extract_date(text: str) -> str | None:
    """从文本中提取日期，返回 YYYY-MM-DD 格式。"""
    m = _DATE_CN_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            pass
    m = _DATE_ISO_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            pass
    return None


def extract_date_range(text: str) -> tuple[str | None, str | None]:
    """从文本中提取日期范围，返回 (开始日期, 结束日期)。"""
    m = _DATE_RANGE_RE.search(text)
    if m:
        return extract_date(m.group(1)), extract_date(m.group(2))
    # 尝试提取两个独立日期
    dates = []
    for dm in re.finditer(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text):
        try:
            dates.append(date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3))).isoformat())
        except ValueError:
            pass
    if len(dates) >= 2:
        return dates[0], dates[1]
    return None, None


def extract_amount(text: str) -> tuple[float | None, str | None]:
    """从文本中提取金额，返回 (数值, 单位)。"""
    m = _AMOUNT_RE.search(text)
    if m:
        val = float(m.group(1).replace(",", ""))
        unit = m.group(2)
        return val, unit
    return None, None


def extract_percent(text: str) -> float | None:
    m = _PERCENT_RE.search(text)
    return float(m.group(1)) if m else None


def extract_company_name(text: str) -> str | None:
    m = _COMPANY_RE.search(text)
    if not m:
        return None
    # 剥离左侧语境词（甲方/乙方/是/为/由…），避免把整串当作公司名
    name = _COMPANY_LEAD_NOISE.sub("", m.group(1))
    return name or None


def extract_address(text: str) -> str | None:
    m = _ADDRESS_RE.search(text)
    return m.group(1) if m else None


def extract_phone(text: str) -> str | None:
    m = _PHONE_RE.search(text)
    return m.group(1) if m else None


def extract_id_number(text: str) -> str | None:
    m = _ID_NUMBER_RE.search(text)
    return m.group(1) if m else None


def extract_number(text: str) -> float | None:
    m = _NUMBER_RE.search(text)
    return float(m.group(1)) if m else None


def extract_enum(text: str, options: list[str]) -> str | None:
    """从文本中匹配枚举选项。

    仅做正向匹配（选项是用户输入的子串），不做反向匹配（用户输入是选项的子串），
    避免"甲"误匹配"甲方"、"不"误匹配"不同意"等误判。
    """
    text_lower = text.lower().strip()
    for opt in options:
        if opt.lower() in text_lower:
            return opt
    return None


def extract_field_value(text: str, field: dict) -> Any:
    """根据字段类型从文本中提取值。"""
    ftype = field.get("type", "string")
    key = field.get("key", "")

    if ftype == "date":
        return extract_date(text)
    elif ftype == "date_range":
        # 返回可直接渲染的字符串：渲染路径统一用 str(value) 插值，
        # 直接回元组会把 ('2024-01-01', '2024-12-31') 写进合同正文。
        start, end = extract_date_range(text)
        if start and end:
            return f"{start} 至 {end}"
        return start or end
    elif ftype == "currency":
        val, unit = extract_amount(text)
        if val is not None:
            return f"{val}{unit}" if unit else str(val)
        return None
    elif ftype == "percentage":
        pct = extract_percent(text)
        return pct if pct is not None else None
    elif ftype == "number":
        num = extract_number(text)
        return num if num is not None else None
    elif ftype == "enum":
        options = field.get("options", [])
        return extract_enum(text, options)
    elif ftype == "boolean":
        text_lower = text.lower().strip()
        # 先检查否定词（多字符优先，避免"不同意"被"同意"误判为 True）
        # "不"太宽泛（"不错"也会误判），改为更精确的否定词组
        no_words = ("不同意", "反对", "否", "没有", "不对", "false", "no")
        if any(w in text_lower for w in no_words):
            return False
        yes_words = ("是", "有", "对", "true", "yes", "同意")
        if any(w in text_lower for w in yes_words):
            return True
        return None
    elif ftype == "address":
        addr = extract_address(text)
        return addr if addr else text.strip()
    elif ftype == "phone":
        phone = extract_phone(text)
        return phone if phone else text.strip()
    elif ftype == "id_number":
        id_num = extract_id_number(text)
        return id_num if id_num else text.strip()
    else:
        # string / text
        if "name" in key and ("party" in key or "甲方" in key or "乙方" in key):
            name = extract_company_name(text)
            if name:
                return name
        if "date" in key.lower() or "日期" in key:
            d = extract_date(text)
            if d:
                return d
        stripped = text.strip()
        return stripped if stripped else None


# ---------------------------------------------------------------------------
# 对话记录解析（API 模式）
# ---------------------------------------------------------------------------


def parse_conversation(dialog: list[dict]) -> dict:
    """从对话记录中提取字段值。"""
    data: dict[str, Any] = {}

    # 先扫描明确的 key=value 格式
    for msg in dialog:
        content = msg.get("content", "")
        for m in re.finditer(r"(\w+)[=:：]\s*(.+?)(?:\n|$)", content):
            key, val = m.group(1).strip(), m.group(2).strip()
            if val:
                data[key] = val

    # 逐轮提取
    for i, msg in enumerate(dialog):
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")

        # 日期
        d = extract_date(content)
        if d:
            context = dialog[i - 1].get("content", "") if i > 0 else ""
            if "签订" in context or "签署" in context:
                data.setdefault("sign_date", d)
            elif "交货" in context or "交付" in context:
                data.setdefault("delivery_date", d)
            elif "起始" in context or "开始" in context:
                data.setdefault("contract_start_date", d)
            elif "到期" in context or "结束" in context:
                data.setdefault("contract_end_date", d)
            else:
                data.setdefault("sign_date", d)

        # 公司名
        name = extract_company_name(content)
        if name:
            if "甲方" in content or "买方" in content or "委托方" in content:
                data.setdefault("party_a_name", name)
            elif "乙方" in content or "卖方" in content or "服务方" in content:
                data.setdefault("party_b_name", name)
            else:
                data.setdefault("party_a_name", name)

        # 金额
        val, unit = extract_amount(content)
        if val is not None:
            key = f"amount_{unit}" if unit else "amount"
            data.setdefault(key, val)

        # 百分比
        pct = extract_percent(content)
        if pct is not None:
            data.setdefault("percentage", pct)

        # 地址
        addr = extract_address(content)
        if addr:
            data.setdefault("address", addr)

        # 电话
        phone = extract_phone(content)
        if phone:
            data.setdefault("phone", phone)

    return data


# ---------------------------------------------------------------------------
# Markdown 合同生成
# ---------------------------------------------------------------------------


def generate_markdown(template: dict, data: dict) -> str:
    """根据模板和数据生成合同 Markdown。"""
    clauses = template.get("clauses", {})
    fields = {f["key"]: f for f in template.get("fields", [])}

    lines: list[str] = []

    # 合同标题
    name_cn = template.get("name_cn", "合同")
    lines.append(f"# {name_cn}\n")

    # 合同编号（如果有）
    if "contract_number" in data:
        lines.append(f"合同编号：{data['contract_number']}\n")

    # 前言
    preamble = clauses.get("preamble", "")
    if preamble:
        # 替换变量
        for key, value in data.items():
            preamble = preamble.replace(f"${{{key}}}", str(value))
        lines.append(preamble)
        lines.append("")

    # 定义条款
    definitions = clauses.get("definitions", "")
    if definitions:
        lines.append("## 第一条 定义与解释")
        for key, value in data.items():
            definitions = definitions.replace(f"${{{key}}}", str(value))
        lines.append(definitions)
        lines.append("")

    # 标的条款
    subject_matter = clauses.get("subject_matter", "")
    if subject_matter:
        lines.append("## 第二条 合同标的")
        for key, value in data.items():
            subject_matter = subject_matter.replace(f"${{{key}}}", str(value))
        lines.append(subject_matter)
        lines.append("")

    # 价款与支付
    price_payment = clauses.get("price_payment", "")
    if price_payment:
        lines.append("## 第三条 价款与支付")
        for key, value in data.items():
            price_payment = price_payment.replace(f"${{{key}}}", str(value))
        lines.append(price_payment)
        lines.append("")

    # 交付条款
    delivery = clauses.get("delivery", "")
    if delivery:
        lines.append("## 第四条 交付与履行")
        for key, value in data.items():
            delivery = delivery.replace(f"${{{key}}}", str(value))
        lines.append(delivery)
        lines.append("")

    # 验收条款
    acceptance = clauses.get("acceptance", "")
    if acceptance:
        lines.append("## 第五条 验收与确认")
        for key, value in data.items():
            acceptance = acceptance.replace(f"${{{key}}}", str(value))
        lines.append(acceptance)
        lines.append("")

    # 质保条款
    warranty = clauses.get("warranty", "")
    if warranty:
        lines.append("## 第六条 质量保证")
        for key, value in data.items():
            warranty = warranty.replace(f"${{{key}}}", str(value))
        lines.append(warranty)
        lines.append("")

    # 违约责任
    liability = clauses.get("liability", "")
    if liability:
        lines.append("## 第七条 违约责任")
        for key, value in data.items():
            liability = liability.replace(f"${{{key}}}", str(value))
        lines.append(liability)
        lines.append("")

    # 保密条款
    confidentiality = clauses.get("confidentiality", "")
    if confidentiality:
        lines.append("## 第八条 保密义务")
        for key, value in data.items():
            confidentiality = confidentiality.replace(f"${{{key}}}", str(value))
        lines.append(confidentiality)
        lines.append("")

    # 知识产权
    intellectual_property = clauses.get("intellectual_property", "")
    if intellectual_property:
        lines.append("## 第九条 知识产权")
        for key, value in data.items():
            intellectual_property = intellectual_property.replace(f"${{{key}}}", str(value))
        lines.append(intellectual_property)
        lines.append("")

    # 合同终止
    termination = clauses.get("termination", "")
    if termination:
        lines.append("## 第十条 合同终止")
        for key, value in data.items():
            termination = termination.replace(f"${{{key}}}", str(value))
        lines.append(termination)
        lines.append("")

    # 争议解决
    dispute = clauses.get("dispute", "")
    if dispute:
        lines.append("## 第十一条 争议解决")
        for key, value in data.items():
            dispute = dispute.replace(f"${{{key}}}", str(value))
        lines.append(dispute)
        lines.append("")

    # 不可抗力
    force_majeure = clauses.get("force_majeure", "")
    if force_majeure:
        lines.append("## 第十二条 不可抗力")
        for key, value in data.items():
            force_majeure = force_majeure.replace(f"${{{key}}}", str(value))
        lines.append(force_majeure)
        lines.append("")

    # 其他约定
    miscellaneous = clauses.get("miscellaneous", "")
    if miscellaneous:
        lines.append("## 第十三条 其他约定")
        for key, value in data.items():
            miscellaneous = miscellaneous.replace(f"${{{key}}}", str(value))
        lines.append(miscellaneous)
        lines.append("")

    # 签署栏
    signatures = clauses.get("signatures", "")
    if signatures:
        lines.append("## 签署栏")
        lines.append("")
        for key, value in data.items():
            signatures = signatures.replace(f"${{{key}}}", str(value))
        lines.append(signatures)
        lines.append("")

    # 附件清单
    lines.append("## 附件清单")
    lines.append("")
    lines.append("1. 附件一：________")
    lines.append("2. 附件二：________")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 数据校验
# ---------------------------------------------------------------------------


def validate_data(template: dict, data: dict) -> list[str]:
    """校验数据完整性，返回缺失的必填字段列表。"""
    missing = []
    for field in template.get("fields", []):
        if field.get("required", False):
            key = field["key"]
            if key not in data or data[key] is None or data[key] == "":
                missing.append(field.get("label", key))
    return missing


# ---------------------------------------------------------------------------
# 交互式收集
# ---------------------------------------------------------------------------


def collect_fields_interactive(template: dict, existing_data: dict | None = None) -> dict:
    """交互式收集合同字段。"""
    data = existing_data.copy() if existing_data else {}
    fields = template.get("fields", [])

    print(f"\n{'='*60}")
    print(f"合同类型：{template.get('name_cn', '')}")
    print(f"{'='*60}\n")

    for field in fields:
        key = field["key"]
        label = field.get("label", key)
        ftype = field.get("type", "string")
        required = field.get("required", False)
        default = field.get("default")
        help_text = field.get("help", "")
        options = field.get("options", [])

        # 如果已有值，跳过
        if key in data and data[key] is not None:
            continue

        # 构造提示
        prompt_parts = [f"请输入{label}"]
        if ftype == "enum" and options:
            prompt_parts.append(f"（选项：{'/'.join(options)}）")
        if default is not None:
            prompt_parts.append(f"（默认：{default}）")
        if help_text:
            prompt_parts.append(f"（{help_text}）")
        if required:
            prompt_parts.append("【必填】")

        prompt = "".join(prompt_parts) + "："

        # 获取用户输入
        user_input = input(prompt).strip()

        # 处理默认值
        if not user_input and default is not None:
            data[key] = default
        elif not user_input and not required:
            continue
        elif not user_input and required:
            print(f"  ⚠️ {label}为必填项，请重新输入")
            # 重新询问
            user_input = input(prompt).strip()
            if not user_input:
                print(f"  ❌ 跳过必填字段：{label}")
                continue

        # 提取字段值
        if user_input:
            value = extract_field_value(user_input, field)
            if value is not None:
                data[key] = value
                print(f"  ✓ 已记录：{value}")
            else:
                data[key] = user_input
                print(f"  ✓ 已记录：{user_input}")

    return data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="对话式合同生成脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python chat_generate_contract.py --template contract-procurement-standard
  python chat_generate_contract.py --conversation dialog.json --output contract.md
  python chat_generate_contract.py --template contract-procurement-standard --data data.json --output preview.md
  python chat_generate_contract.py --list-templates
        """
    )

    parser.add_argument("--template", "-t", help="合同模板ID")
    parser.add_argument("--data", "-d", help="已有数据JSON文件")
    parser.add_argument("--output", "-o", help="输出文件路径")
    parser.add_argument("--conversation", "-c", help="对话记录JSON文件")
    parser.add_argument("--list-templates", "-l", action="store_true", help="列出所有合同模板")
    parser.add_argument("--contract-type", "-ct", help="按合同类型筛选模板")

    args = parser.parse_args()

    # 列出模板
    if args.list_templates:
        templates = list_templates(args.contract_type)
        print(f"\n共 {len(templates)} 个合同模板：\n")
        for t in templates:
            print(f"  {t['template_id']}")
            print(f"    名称：{t['name_cn']}")
            print(f"    类型：{t['contract_type']}")
            print(f"    字段数：{t['fields_count']}")
            print(f"    说明：{t['description']}")
            print()
        return

    # 对话记录模式
    if args.conversation:
        dialog_path = Path(args.conversation)
        if not dialog_path.exists():
            print(f"错误：对话记录文件不存在 {dialog_path}", file=sys.stderr)
            sys.exit(2)
        dialog = _load_json(dialog_path)
        data = parse_conversation(dialog)

        # 如果有模板，用模板生成
        if args.template:
            template = find_template(args.template)
            if template:
                markdown = generate_markdown(template, data)
            else:
                print(f"警告：未找到模板 {args.template}，使用通用格式", file=sys.stderr)
                markdown = json.dumps(data, ensure_ascii=False, indent=2)
        else:
            markdown = json.dumps(data, ensure_ascii=False, indent=2)

        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(markdown, encoding="utf-8")
            print(f"合同已生成：{output_path}")
        else:
            print(markdown)
        return

    # 模板模式
    if args.template:
        template = find_template(args.template)
        if not template:
            print(f"错误：未找到模板 {args.template}", file=sys.stderr)
            sys.exit(2)

        # 加载已有数据
        data = {}
        if args.data:
            data_path = Path(args.data)
            if data_path.exists():
                data = _load_json(data_path)

        # 交互式收集
        data = collect_fields_interactive(template, data)

        # 生成 Markdown
        markdown = generate_markdown(template, data)

        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(markdown, encoding="utf-8")
            print(f"\n合同已生成：{output_path}")

            # 同时保存数据
            data_path = output_path.with_suffix(".json")
            data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"数据已保存：{data_path}")
        else:
            print(markdown)
        return

    # 无参数时显示帮助
    parser.print_help()


if __name__ == "__main__":
    main()
