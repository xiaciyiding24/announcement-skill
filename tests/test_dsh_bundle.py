# -*- coding: utf-8 -*-
"""DSH 插件包契约回归（v1.6.0）。

这些检查只读本地文件：bundle 入口、双语 locale、详情配图、随包指南和文件白名单。
真正的 dsh 安装与 MCP 握手由 hooks/发布流程验证，这里先把可离线判定的事实锁住。
"""
from __future__ import annotations

import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_PACKAGE = "dsh-announcement-skill"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _json(rel: str) -> dict:
    return json.loads(_read(rel))


def _svg_root(rel: str):
    return ET.parse(ROOT / rel).getroot()


class TestDshManifest:
    def test_package_identity_and_bundle_entry(self):
        pkg = _json("package.json")
        skill_version = re.search(r"(?m)^version:\s*([0-9.]+)\s*$", _read("SKILL.md")).group(1)
        assert pkg["name"] == MAIN_PACKAGE
        assert pkg["version"] == skill_version
        assert pkg["license"] == "MIT"
        assert pkg["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"
        assert (ROOT / pkg["dsh"]["bundle"]["patch"]).is_file()
        assert pkg["engines"]["dsh"] == "^0.3.0-rc.4"

    def test_exports_include_package_manifest_locale_and_icon(self):
        pkg = _json("package.json")
        exports = pkg["exports"]
        for key in ("./package.json", "./locale/*.json", "./icon.svg"):
            assert key in exports, f"exports 缺少 {key}"
        assert pkg["icon"] == "./icon.svg"
        assert Path(pkg["icon"]).exists() or (ROOT / pkg["icon"]).is_file()

    def test_files_whitelist_contains_all_assets_and_no_dev_content(self):
        pkg = _json("package.json")
        entries = set(pkg["files"])
        required = {
            "cordis.patch.yml", "locale", "docs", "icon.svg", "assets", "skill",
            "scripts", "templates", "rules", "presets", "references", "fonts",
            "agents", "README.md", "LICENSE", "SKILL.md", "requirements.txt",
            "pyproject.toml", "setup.sh",
        }
        assert required <= entries, f"files 缺项：{sorted(required - entries)}"
        assert not ({"tests", "library", "node_modules"} & entries)
        for entry in pkg["files"]:
            assert (ROOT / entry).exists(), f"files 项不存在：{entry}"

    def test_bundle_patch_wires_mcp_and_guide_by_installed_package(self):
        text = _read("cordis.patch.yml")
        assert "name: '@deepseek-ai/dsh-mcp-client'" in text
        assert "name: '@deepseek-ai/dsh-skill-filesystem'" in text
        assert "serverName: announcement" in text
        assert "transport: stdio" in text
        assert "command: !!js process.execPath" in text
        assert "toolCallTimeoutMs: 120000" in text
        assert "failOnStartupError: true" in text
        assert "providerName: announcement-skill-plugin" in text
        assert "includeDefaultRoots: false" in text
        assert "watch: false" in text
        assert "bundledSkillDir: !!js" in text
        assert text.count("createRequire(baseUrl).resolve('dsh-announcement-skill/package.json')") == 3
        assert "createRequire(baseUrl).resolve('dsh-announcement-skill/package.json')" in text
        assert "D:\\" not in text and "C:\\" not in text


class TestDshLocaleAndArtwork:
    def test_both_locales_are_valid_and_describe_real_capabilities(self):
        zh = _json("locale/zh.json")["meta"]
        en = _json("locale/en.json")["meta"]
        assert zh["title"] == "公告与合同合规工具"
        assert en["title"] == "Announcement & Contract Compliance Toolkit"
        for lang, meta in (("zh", zh), ("en", en)):
            assert len(meta["description"]) >= 300, f"{lang} 描述太短"
            assert "28" in meta["description"] and "mcp__announcement__" in meta["description"]
            assert "Python 3.8" in meta["description"]
            assert "93" in meta["description"] and "25" in meta["description"]
            assert "6" in meta["description"]

    def test_detail_documents_are_one_markdown_image_each(self):
        for lang, detail_name in (("zh", "docs/DETAIL.zh.md"), ("en", "docs/DETAIL.md")):
            assert _json(f"locale/{lang}.json")["meta"]["detail"] == detail_name
            lines = [line for line in _read(detail_name).splitlines() if line.strip()]
            assert len(lines) == 1, f"{detail_name} 必须恰好一行详情图"
            assert re.fullmatch(r"!\[[^\]]+\]\(preview\.svg\)", lines[0].strip()), detail_name

    def test_preview_and_icon_are_self_contained_vector_art(self):
        preview = _svg_root("docs/preview.svg")
        assert preview.attrib.get("width") == "640"
        assert preview.attrib.get("height") == "300"
        assert preview.attrib.get("viewBox") == "0 0 640 300"
        icon = _svg_root("icon.svg")
        assert icon.attrib.get("width") == "36"
        assert icon.attrib.get("height") == "36"
        for name, root in (("docs/preview.svg", preview), ("icon.svg", icon)):
            banned = {"text", "script", "foreignobject", "style", "image"}
            for el in root.iter():
                local = el.tag.rsplit("}", 1)[-1].lower()
                assert local not in banned, f"{name} 出现不允许的 <{local}>"
                for attr in el.attrib:
                    assert not attr.lower().startswith("on"), f"{name} 出现事件处理器 {attr}"
                    assert not attr.lower().endswith(("href", "src")) or el.attrib[attr].startswith("#"), (
                        f"{name} 存在外链属性 {attr}")

    def test_market_icon_png_is_512_square(self):
        data = (ROOT / "assets/store-icon.png").read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (512, 512)


class TestBundledDshGuide:
    def test_guide_frontmatter_and_environment_first_workflow(self):
        text = _read("skill/announcement-contract-toolkit/SKILL.md")
        assert text.startswith("---\nname: announcement-contract-toolkit\n")
        assert "mcp__announcement__check_environment" in text
        assert "mcp__announcement__list_announcement_templates" in text
        assert "missing_fields" in text and "unfilled_placeholders" in text
        assert "不构成法律意见" in text
        assert "网络" in text or "联网" in text

    def test_guide_names_all_28_tools(self):
        text = _read("skill/announcement-contract-toolkit/SKILL.md")
        source = _read("scripts/mcp_server.py")
        block = re.search(r"TOOL_DEFS\s*=\s*\[(.*?)\n\]", source, re.S).group(1)
        names = re.findall(r'\(\s*"([a-z_]+)"\s*,', block)
        assert len(names) == 28
        assert [n for n in names if n not in text] == []

    def test_readme_presents_chinese_and_english(self):
        text = _read("README.md")
        assert "公告与合同合规工具" in text
        assert "Announcement & Contract Compliance Toolkit" in text
        assert "## 中文" in text and "## English" in text
        assert "docs/preview.svg" in text
