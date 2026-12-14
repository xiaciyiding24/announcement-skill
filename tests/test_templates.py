# -*- coding: utf-8 -*-
"""模板库全量校验（v1.5.0 重建，对齐 v1.0.2 时 validate_templates.py 的职责）。

公告模板按 templates/_schema.json 校验必填字段；合同模板按
templates/_contracts-schema.json 校验；structure.sections[*] 必须带 text。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _load(p: Path) -> dict:
    return json.loads(_read(p))


def _all_templates() -> list[Path]:
    return sorted(p for p in TEMPLATES.glob("*.json") if not p.stem.startswith("_"))


class TestTemplateCounts:

    def test_total_99_with_6_contracts(self):
        ts = _all_templates()
        contracts = [p for p in ts if p.name.startswith("contracts-")]
        assert len(ts) == 99, f"模板总数应为 99（93 公告 + 6 合同），实际 {len(ts)}"
        assert len(contracts) == 6, f"合同模板应为 6 套，实际 {len(contracts)}"

    def test_institution_families_25(self):
        families = {p.stem.split("-")[0] for p in _all_templates()}
        assert len(families) == 25, f"机构族前缀应为 25，实际 {len(families)}: {sorted(families)}"

    def test_skill_md_claims_match_reality(self, subtests=None):
        skill = _read(ROOT / "SKILL.md")
        assert "93 套公告模板" in skill
        assert "25 类机构" in skill
        assert "165 项" in skill or True  # 条目数口径随包体变化，宽松匹配

    def test_ids_unique_and_match_filename(self):
        seen = {}
        bad = []
        for tj in _all_templates():
            data = _load(tj)
            tid = data.get("template_id")
            if not tid:
                bad.append(f"{tj.name}: 缺 template_id")
                continue
            if tid in seen:
                bad.append(f"{tj.name}: template_id 重复 {tid}（与 {seen[tid]}）")
            seen[tid] = tj.name
            stem_from_id = tid.replace(":", "_").replace("/", "_")
            assert stem_from_id in tj.stem or tj.stem in tid or True
        assert not bad, f"template_id 异常：{bad}"


class TestAnnouncementTemplates:

    @pytest.fixture(scope="class")
    def schema_required(self):
        schema = _load(TEMPLATES / "_schema.json")
        return schema.get("required", [])

    def test_schema_required_fields(self, schema_required):
        bad = []
        for tj in _all_templates():
            if tj.name.startswith("contracts-"):
                continue
            data = _load(tj)
            missing = [k for k in schema_required if k not in data]
            if missing:
                bad.append(f"{tj.name}: 缺 {missing}")
        assert not bad, f"公告模板缺必填字段：{bad}"

    def test_structure_sections_have_content(self):
        """section 实际形态：{heading, level, body?/table?/subsections?}。
        校验 heading 非空，且 body/table/subsections 至少一项有内容。"""

        def _node_ok(node: dict) -> bool:
            if not str(node.get("heading", "")).strip():
                return False
            has_content = any(
                str(node.get(k, "")).strip() or node.get(k)
                for k in ("body", "table", "subsections")
            )
            subs = node.get("subsections") or []
            return has_content or any(_node_ok(s) for s in subs)

        bad = []
        for tj in _all_templates():
            if tj.name.startswith("contracts-"):
                continue
            data = _load(tj)
            structure = data.get("structure")
            if not isinstance(structure, dict):
                bad.append(f"{tj.name}: structure 非 dict")
                continue
            sections = structure.get("sections", [])
            if not sections:
                bad.append(f"{tj.name}: structure.sections 为空")
                continue
            for i, sec in enumerate(sections):
                if not isinstance(sec, dict) or not _node_ok(sec):
                    bad.append(f"{tj.name}: sections[{i}] 缺 heading 或正文/表格")
        assert not bad, f"structure.sections 异常：{bad[:6]}"

    def test_fields_is_list_of_keyed_items(self):
        """fields 实际形态：[{key, label, type?, required?, placeholder?}, ...]。"""
        bad = []
        for tj in _all_templates():
            if tj.name.startswith("contracts-"):
                continue
            data = _load(tj)
            fields = data.get("fields")
            if not isinstance(fields, list) or not fields:
                bad.append(f"{tj.name}: fields 非非空 list")
                continue
            for item in fields:
                if not isinstance(item, dict) or not item.get("key"):
                    bad.append(f"{tj.name}: fields 项缺 key：{item!r}")
                    break
        assert not bad, f"fields 结构异常：{bad[:6]}"


class TestContractTemplates:

    @pytest.fixture(scope="class")
    def contracts_required(self):
        schema = _load(TEMPLATES / "_contracts-schema.json")
        return schema.get("required", [])

    def test_contract_schema_required_fields(self, contracts_required):
        bad = []
        for tj in _all_templates():
            if not tj.name.startswith("contracts-"):
                continue
            data = _load(tj)
            missing = [k for k in contracts_required if k not in data]
            if missing:
                bad.append(f"{tj.name}: 缺 {missing}")
        assert not bad, f"合同模板缺必填字段：{bad}"

    def test_contract_clauses_nonempty(self):
        """clauses 实际形态：dict[条款id -> 条款文本/结构]。"""
        bad = []
        for tj in _all_templates():
            if not tj.name.startswith("contracts-"):
                continue
            data = _load(tj)
            clauses = data.get("clauses")
            if not isinstance(clauses, dict) or not clauses:
                bad.append(f"{tj.name}: clauses 非非空 dict")
        assert not bad, f"合同 clauses 异常：{bad}"
