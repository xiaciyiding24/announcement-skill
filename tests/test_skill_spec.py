#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_skill_spec.py — WorkBuddy 技能规范回归（https://open.workbuddy.cn/docs/skill）

覆盖规范里可静态判定的条款：
    - SKILL.md frontmatter 8 项必填 + examples_zh/en 双语示例
    - description 写清用途 + 触发词
    - references/ 全部用 @references/xxx.md 引用，无死链、无孤儿
    - scripts/ 命令与依赖、templates/ 用途在正文声明
    - 版本链、LF/无 BOM、无块标量

开发期测试文件，不随技能包上传（build_skill_zip.py 的 DEV_ONLY_DIRS 排除 tests/）。
"""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REQUIRED_FM = ["name", "display_name", "display_name_en", "description",
               "description_zh", "description_en", "version", "author"]


@pytest.fixture(scope="module")
def skill_md():
    return (ROOT / "SKILL.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def frontmatter(skill_md):
    parts = skill_md.split("---", 2)
    assert len(parts) == 3, "SKILL.md 必须有且只有一对简单的 --- 分隔符"
    return parts[1].strip("\n")


def _field(frontmatter, key):
    m = re.search(r"(?m)^%s:\s*(.+)$" % re.escape(key), frontmatter)
    return m.group(1).strip().strip('"').strip("'") if m else None


# ------------------------------------------------------------- frontmatter
def test_八项必填字段齐全(frontmatter):
    for key in REQUIRED_FM:
        assert re.search(r"(?m)^%s:\s*\S" % re.escape(key), frontmatter), "缺 %s" % key


def test_ename格式合法(frontmatter):
    name = _field(frontmatter, "name")
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name), name
    assert name == ROOT.name == "announcement-skill"


def test_严格YAML可解析(frontmatter):
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(frontmatter)
    assert isinstance(data, dict)
    assert data["name"] == ROOT.name
    for key in ("examples_zh", "examples_en"):
        assert isinstance(data[key], list) and len(data[key]) >= 3


def test_examples_demo双语文案对应(frontmatter):
    zh = re.findall(r"(?m)^-\s+(.+)$", frontmatter.split("examples_zh:")[1].split("examples_en:")[0])
    en = re.findall(r"(?m)^-\s+(.+)$", frontmatter.split("examples_en:")[1])
    assert len(zh) == len(en) >= 3
    assert all(len(s.strip().strip('"')) > 10 for s in zh + en)


def test_description含用途和触发词(frontmatter):
    desc = _field(frontmatter, "description")
    assert len(desc) >= 80, "description 太短"
    assert re.search(r"当用户|需要.{0,20}时", desc), "缺触发场景"
    assert re.search(r"时使用|使用本技能", desc), "没写清何时调用"
    assert "公告" in desc, "没写清用途"


def test_无块标量(frontmatter):
    for line in frontmatter.splitlines():
        key, _, val = line.partition(":")
        if re.fullmatch(r"[a-z_]+", key.strip()):
            assert val.strip() not in (">", "|", ">-", "|-", ">+", "|+"), \
                "块标量会被上传器读成空：%s" % key


def test_文件名干净(skill_md):
    raw = (ROOT / "SKILL.md").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "不能带 BOM"
    assert b"\r" not in raw, "必须 LF 行尾"
    assert len(raw) < 40960


# ------------------------------------------------------------- references
def test_参考文档全部以_at_符号引用(skill_md):
    refs = {p.name for p in (ROOT / "references").glob("*.md")}
    assert len(refs) >= 10
    cited = set(re.findall(r"@references/([A-Za-z0-9_.\-]+\.md)", skill_md))
    assert refs <= cited, "未用 @references/ 引用：%s" % sorted(refs - cited)
    assert cited <= refs, "引用了不存在的文档：%s" % sorted(cited - refs)


def test_无裸references路径(skill_md):
    plain = re.findall(r"(?<![@\w])references/[A-Za-z0-9_.\-]+\.md", skill_md)
    assert not plain, "发现 %d 处裸引用，应写 @references/xxx.md" % len(plain)


# ------------------------------------------------------------- resources
def test_scripts命令已声明(skill_md):
    for script in ("env_check.py", "chat_generate.py", "audit_announcement.py",
                   "mcp_server.py"):
        assert "scripts/" + script in skill_md, "未声明 %s 的调用方式" % script


def test_templates_h与命名契约已声明(skill_md):
    assert "`templates/`" in skill_md
    assert "templates/<机构>-<类型>.json" in skill_md


def test_allowed_tools可选但格式正确(frontmatter):
    val = _field(frontmatter, "allowed-tools")
    if val:
        assert re.fullmatch(r"[\w.\-]+(?:\s*,\s*[\w.\-]+)*", val), val


# ------------------------------------------------------------- 版本链
def test_五处版本一致(frontmatter):
    ver = _field(frontmatter, "version")
    assert re.fullmatch(r"\d+\.\d+\.\d+", ver)
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == ver
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^version\s*=\s*"%s"' % re.escape(ver), pyproject)
    assert ver in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()[0]
    mcp = (ROOT / "scripts" / "mcp_server.py").read_text(encoding="utf-8")
    assert re.search(r'(?m)^VERSION\s*=\s*"%s"' % re.escape(ver), mcp)


def test_H1和changelog带版本(frontmatter, skill_md):
    ver = _field(frontmatter, "version")
    assert re.search(r"^# .*v%s" % re.escape(ver), skill_md, re.M)
    log = (ROOT / "references" / "changelog.md").read_text(encoding="utf-8")
    assert re.search(r"(?m)^## v%s\b" % re.escape(ver), log)


def test_工具数与源码一致(frontmatter, skill_md):
    desc = _field(frontmatter, "description_zh")
    m = re.search(r"(\d+) 个工具", desc)
    assert m, "description_zh 必须写清 MCP 工具数"
    src = (ROOT / "scripts" / "mcp_server.py").read_text(encoding="utf-8")
    defs = re.search(r"TOOL_DEFS\s*=\s*\[(.*?)\n\]", src, re.S)
    actual = len(re.findall(r'^\s*\(\s*"', defs.group(1), re.M))
    assert int(m.group(1)) == actual
