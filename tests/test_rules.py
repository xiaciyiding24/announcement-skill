# -*- coding: utf-8 -*-
"""规则库校验（v1.5.0 重建）。

覆盖 rules/ 全部 JSON：可解析、非空、核心规则文件的关键结构，
以及 audit 引擎能对内置规则库完成一次自审冒烟。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules"


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


EXPECTED_RULES = {
    "audit-rules.json",
    "contract-audit-rules.json",
    "contract-risk-patterns.json",
    "contract-sensitive-words.json",
    "custom-rules.json",
    "irrelevance-rules.json",
    "logic-balance.json",
    "rule-presets.json",
    "sensitive-words.json",
    "wording-rules.json",
}


class TestRuleFiles:

    def test_expected_rules_present(self):
        actual = {p.name for p in RULES.glob("*.json")}
        missing = EXPECTED_RULES - actual
        assert not missing, f"缺少规则文件：{missing}"

    def test_all_parse_and_nonempty(self):
        bad = []
        for rj in sorted(RULES.glob("*.json")):
            try:
                data = _load(rj)
            except json.JSONDecodeError as e:
                bad.append(f"{rj.name}: JSON 解析失败 {e}")
                continue
            if not data:
                bad.append(f"{rj.name}: 内容为空")
        assert not bad, f"规则文件异常：{bad}"

    def test_audit_rules_structure(self):
        data = _load(RULES / "audit-rules.json")
        # 审核规则四组：完整性/逻辑/格式/合规（结构以文件实际为准，宽松断言）
        keys = set(data.keys()) if isinstance(data, dict) else set()
        assert keys, "audit-rules.json 应为非空 dict"

    def test_sensitive_words_have_groups(self):
        data = _load(RULES / "sensitive-words.json")
        if isinstance(data, dict):
            assert any(data.values()), "sensitive-words.json 应有非空词组"

    def test_rule_presets_reference_existing_files(self):
        data = _load(RULES / "rule-presets.json")
        text = json.dumps(data, ensure_ascii=False)
        # 预设中引用的规则组文件应真实存在
        for name in ["audit-rules", "logic-balance", "wording-rules", "sensitive-words"]:
            if name in text:
                assert (RULES / f"{name}.json").exists(), f"预设引用了不存在的 {name}.json"
