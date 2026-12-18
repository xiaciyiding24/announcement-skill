# -*- coding: utf-8 -*-
"""发布一致性闸门（v1.5.0 重建）。

历史背景：v1.0.1/v1.0.2 曾建过 tests/test_v101_fixes.py 与 tests/test_v102_fixes.py，
但该批测试文件在目录搬移中丢失，而 changelog 仍在声称它们存在——本文件重建
版本链/计数/健康度闸门，并把「changelog 声称的资产必须真实存在」纳入检查。

设计原则：期望值一律从单一来源反查（SKILL.md frontmatter 的 version），本文件
不硬编码版本号。
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
REFS = ROOT / "references"
BANNED_SUFFIXES = {".pyc", ".pyo", ".pyd", ".so", ".dll", ".png", ".jpg", ".jpeg",
                   ".gif", ".ico", ".svg", ".db", ".sqlite3", ".exe", ".whl"}
# DSH bundle 只允许这三份固定配图；其余内容型二进制仍禁入源码。
DSH_ARTWORK = {"icon.svg", "docs/preview.svg", "assets/store-icon.png", "assets/cover.png"}


def _read(p: Path) -> str:
    assert p.exists(), f"缺少文件：{p}"
    return p.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def skill_text() -> str:
    return _read(ROOT / "SKILL.md")


@pytest.fixture(scope="module")
def version() -> str:
    m = re.search(r"^version:\s*([0-9]+(?:\.[0-9]+)*)\s*$",
                  _read(ROOT / "SKILL.md"), re.M)
    assert m, "SKILL.md frontmatter 缺少 version: 行"
    return m.group(1)


# ---------------------------------------------------------------------------
# 一、版本链
# ---------------------------------------------------------------------------

class TestVersionChain:

    def test_package_json_version(self, version):
        data = json.loads(_read(ROOT / "package.json"))
        assert data["version"] == version

    def test_pyproject_version(self, version):
        m = re.search(r'version\s*=\s*"([^"]+)"', _read(ROOT / "pyproject.toml"))
        assert m and m.group(1) == version

    def test_mcp_server_version(self, version):
        src = _read(SCRIPTS / "mcp_server.py")
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', src)
        assert m, "mcp_server.py 缺少 VERSION 常量"
        assert m.group(1) == version

    def test_skill_h1_and_changelog_carry_version(self, skill_text, version):
        h1 = re.search(r"^# (.+)$", skill_text, re.M)
        assert h1 and version in h1.group(1), "SKILL.md H1 未携带当前版本号"
        notes = _read(REFS / "changelog.md")
        assert re.search(rf"^## v{re.escape(version)}\b", notes, re.M), (
            "references/changelog.md 缺少当前版本条目（## vX.Y.Z 格式）")


# ---------------------------------------------------------------------------
# 二、changelog 声称的资产必须真实存在（历史教训：tests 曾整体丢失）
# ---------------------------------------------------------------------------

class TestChangelogClaims:

    def test_tests_directory_exists_with_files(self):
        tests = sorted(p.name for p in (ROOT / "tests").glob("test_*.py"))
        assert len(tests) >= 3, f"tests/ 应有至少 3 个测试文件，实际 {tests}"

    def test_validate_templates_test_exists(self):
        assert (ROOT / "tests" / "test_templates.py").exists(), (
            "changelog 提及的模板全量校验应以 tests/test_templates.py 落地")

    def test_references_all_exist(self):
        refs = sorted(p.name for p in REFS.glob("*.md"))
        assert len(refs) == 11, f"references 应为 11 篇（v1.4.1 合并后口径），实际 {len(refs)}"

    def test_mcp_tool_defs_reference_real_functions(self):
        src = _read(SCRIPTS / "mcp_server.py")
        tree = ast.parse(src)
        defined = {n.name for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        block = re.search(r"TOOL_DEFS\s*=\s*\[(.*?)\n\]", src, re.S)
        assert block, "找不到 TOOL_DEFS"
        entries = re.findall(r'\(\s*"([a-z_]+)"\s*,\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)',
                             block.group(1))
        missing = [name for name, fn in entries if fn not in defined]
        assert not missing, f"TOOL_DEFS 引用了不存在的函数：{missing}"


# ---------------------------------------------------------------------------
# 三、MCP 工具与文档口径一致
# ---------------------------------------------------------------------------

class TestMcpConsistency:

    def test_tool_count_matches_skill_claim(self, skill_text):
        m = re.search(r"stdio MCP Server 暴露\s*(\d+)\s*个工具", skill_text)
        assert m, "SKILL.md 未声明 MCP 工具数"
        claimed = int(m.group(1))
        src = _read(SCRIPTS / "mcp_server.py")
        block = re.search(r"TOOL_DEFS\s*=\s*\[(.*?)\n\]", src, re.S).group(1)
        n = len(re.findall(r'\(\s*"[a-z_]+"\s*,', block))
        assert n == claimed, f"SKILL 声称 {claimed} 个工具，mcp_server 实为 {n}"

    def test_mcp_server_imports_clean(self):
        sys.path.insert(0, str(SCRIPTS))
        import importlib.util
        spec = importlib.util.spec_from_file_location("_mcp_probe", SCRIPTS / "mcp_server.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.VERSION
        assert mod.TOOL_COUNT >= 25


# ---------------------------------------------------------------------------
# 四、脚本与安全件健康
# ---------------------------------------------------------------------------

class TestScriptsHealth:

    def test_all_scripts_compile(self):
        bad = []
        for py in sorted(SCRIPTS.glob("*.py")):
            try:
                ast.parse(_read(py))
            except SyntaxError as e:
                bad.append(f"{py.name}: {e}")
        assert not bad, f"语法错误：{bad}"

    def test_paths_sanitizer_blocks_traversal(self):
        """safe_name 的安全不变量：输出不含路径分隔符（/ 与 \\），
        因此无论 '.' 序列如何都不会发生目录穿越。"""
        sys.path.insert(0, str(SCRIPTS))
        import _paths
        for evil in ["../x", "a/../..", "..\\..\\etc", "CON.txt", "a/b/../../c", ".."]:
            out = _paths.safe_name(evil)
            assert "/" not in out and "\\" not in out, \
                f"safe_name 输出含路径分隔符：{evil!r} -> {out!r}"
            assert Path(out).name == out, f"safe_name 输出非纯文件名：{evil!r} -> {out!r}"


# ---------------------------------------------------------------------------
# 五、分发卫生
# ---------------------------------------------------------------------------

class TestDistributionHygiene:

    def test_no_content_binaries_in_source(self):
        """内容型二进制一律禁止。.pyc/__pycache__ 属跑测试的可再生缓存，
        由 build_skill_zip.py 在打包前清理，不在此列。"""
        content_binaries = BANNED_SUFFIXES - {".pyc", ".pyo"}
        # README 功能配图与 DSH 公告插件配图属审核过的文档资产；其余内容二进制仍然禁止。
        hits = [str(p.relative_to(ROOT)).replace("\\", "/") for p in ROOT.rglob("*")
                if p.is_file() and p.suffix.lower() in content_binaries
                and str(p.relative_to(ROOT)).replace("\\", "/") not in DSH_ARTWORK]
        assert not hits, f"源目录存在平台禁止的内容文件：{hits}"

    def test_no_hook_state_dirs(self):
        """.mimosa 是 ZCode 钩子会话状态（每个会话编辑都会再生），
        上传/打包前必须清场——build_skill_zip.py 的清理步骤负责。"""
        junk = [str(d.relative_to(ROOT)) for d in ROOT.rglob("*")
                if d.is_dir() and d.name == ".mimosa"]
        assert not junk, f"存在 .mimosa 钩子状态目录（打包前应被清理）：{junk}"

    def test_md_relative_links_alive(self):
        dead = []
        for md in ROOT.rglob("*.md"):
            for target in re.findall(r"\]\(([^)\s]+)\)", _read(md)):
                if target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                if not (md.parent / target.split("#")[0]).exists():
                    dead.append(f"{md.name}] {target}")
        assert not dead, f"死链：{dead}"


# ---------------------------------------------------------------------------
# 六、规则库（模板库测试见 test_templates.py / test_rules.py）
# ---------------------------------------------------------------------------

class TestRuleLibraryBasics:

    def test_rule_files_parse_and_nonempty(self):
        bad = []
        for rj in sorted((ROOT / "rules").glob("*.json")):
            try:
                data = json.loads(_read(rj))
            except json.JSONDecodeError as e:
                bad.append(f"{rj.name}: JSON 解析失败 {e}")
                continue
            if not data:
                bad.append(f"{rj.name}: 内容为空")
        assert not bad, f"规则文件异常：{bad}"
