# -*- coding: utf-8 -*-
"""内置 stdio MCP 协议回归（v1.6.0，零 SDK 依赖）。

不启动真实子进程：直接在模块上验 initialize / tools/list / tools/call、
JSON-RPC 错误码、参数校验和脱敏错误，避免测试受系统解释器影响。
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MCP_PATH = ROOT / "scripts" / "mcp_server.py"


@pytest.fixture(scope="module")
def mcp():
    sys.path.insert(0, str(MCP_PATH.parent))
    spec = importlib.util.spec_from_file_location("_mcp_core_probe", MCP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rpc(mcp, msg_id, method, params=None):
    msg = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        msg["params"] = params
    return mcp.handle_message(msg)


class TestToolSchemas:
    def test_28_unique_tools_have_derived_object_schemas(self, mcp):
        defs = mcp.list_tool_definitions()
        assert mcp.TOOL_COUNT == 28
        assert [d["name"] for d in defs] == mcp.TOOL_NAMES
        assert len({d["name"] for d in defs}) == 28
        for d in defs:
            assert isinstance(d["description"], str) and len(d["description"]) > 5
            schema = d["inputSchema"]
            assert schema["type"] == "object"
            assert schema["additionalProperties"] is False
            assert set(schema.get("required", [])) <= set(schema["properties"])
            for spec in schema["properties"].values():
                assert spec["type"] in {"string", "integer", "boolean", "number"}

    def test_derived_schema_keeps_required_defaults_and_integer_types(self, mcp):
        defs = {d["name"]: d for d in mcp.list_tool_definitions()}
        gen = defs["generate_announcement"]["inputSchema"]
        assert gen["required"] == ["template_id"]
        assert gen["properties"]["data_json"] == {"type": "string", "default": "{}"}
        parse = defs["parse_pdf_document"]["inputSchema"]
        assert parse["required"] == ["input_path"]
        assert parse["properties"]["dpi"]["type"] == "integer"
        assert parse["properties"]["dpi"]["default"] == 200
        assert defs["ocr_image_document"]["inputSchema"]["properties"]["gpt_fallback"]["type"] == "boolean"


class TestArgumentValidation:
    def test_unknown_missing_and_wrong_scalar_are_rejected(self, mcp):
        with pytest.raises(mcp.ToolArgumentError, match="unknown argument"):
            mcp._validate_arguments("list_style_presets", {"bogus": 1})
        with pytest.raises(mcp.ToolArgumentError, match="missing required"):
            mcp._validate_arguments("generate_announcement", {})
        with pytest.raises(mcp.ToolArgumentError, match="must be of type integer"):
            mcp._validate_arguments("parse_pdf_document", {"input_path": "x.pdf", "dpi": True})
        with pytest.raises(mcp.ToolArgumentError, match="must be of type string"):
            mcp._validate_arguments("generate_announcement", {"template_id": 12})

    def test_valid_call_returns_structured_result_without_error(self, mcp):
        result, is_error = mcp.call_tool("list_style_presets", {})
        assert is_error is False
        assert isinstance(result, dict) and result.get("ok") is not False
        assert result.get("error") is None

    def test_announcement_list_no_longer_leaks_contract_templates(self, mcp):
        result, is_error = mcp.call_tool("list_announcement_templates", {})
        assert is_error is False
        items = result["templates"]
        assert result["count"] == len(items) == 93
        ids = [item["template_id"] for item in items]
        assert ids and not any(str(tid).startswith("contracts-") for tid in ids)

    def test_tool_exception_is_redacted_and_marked_as_error(self, mcp):
        def boom():
            raise RuntimeError(str(mcp.SKILL_DIR / "private-detail.txt"))

        mcp.TOOL_BY_NAME["__probe_boom__"] = boom
        try:
            result, is_error = mcp.call_tool("__probe_boom__", {})
        finally:
            mcp.TOOL_BY_NAME.pop("__probe_boom__", None)
        assert is_error is True
        assert result["ok"] is False
        assert "<SKILL_DIR>" in result["error"]
        assert "private-detail.txt" in result["error"]
        assert str(mcp.SKILL_DIR) not in result["error"]


class TestEnvironmentReadiness:
    def test_environment_separates_basic_runtime_and_capability_readiness(self, mcp, monkeypatch):
        import platform
        import env_check

        monkeypatch.setattr(env_check, "find_python", lambda: (sys.executable, sys.executable + ".py311"))
        monkeypatch.setattr(env_check, "check_py_deps", lambda exe, names: {
            name: (name == "docx" if exe == sys.executable else name == "playwright")
            for name in names
        })
        monkeypatch.setattr(env_check, "check_fonts", lambda: {"SimSun": True})
        monkeypatch.setattr(env_check, "check_libreoffice", lambda: None)
        monkeypatch.setattr(env_check, "check_tesseract", lambda: (None, []))
        monkeypatch.setattr(env_check, "check_node_docx", lambda: {"ready": False})
        monkeypatch.setattr(env_check, "check_env_vars", lambda: {"OPENAI_API_KEY": False, "MX_APIKEY": False})

        report = mcp.check_environment()
        assert report["ok"] is True
        assert report["ok_scope"] == "basic_runtime_only"
        assert "不代表" in report["readiness_note"]

        py = report["python"]
        assert py["default"] == sys.executable
        assert py["version"] == platform.python_version()
        assert py["version"] != py["default"]
        assert py["dependencies"]["docx"] is True
        assert py["dependencies"]["requests"] is False
        assert py["system_py311_dependencies"]["playwright"] is True
        assert py["system_py311_dependencies"]["fitz"] is False

        caps = report["capabilities"]
        assert caps["docx_export"]["ready"] is True
        assert caps["docx_export"]["missing"] == []
        assert "python-docx" in caps["docx_export"]["note"]
        assert caps["public_search_and_crawl"]["ready"] is False
        assert caps["public_search_and_crawl"]["missing"] == ["requests", "bs4", "lxml"]
        assert caps["pdf_parse"]["ready"] is False
        assert caps["image_ocr"]["ready"] is False
        assert "PIL" in caps["image_ocr"]["missing"]
        assert caps["pdf_export"]["ready"] is True
        assert caps["pdf_export"]["missing"] == []


class TestEditablePreview:
    def test_editable_preview_uses_sticky_toolbar_and_flat_field_lines(self, mcp):
        result = mcp.preview_announcement_html(
            "association-member-meeting", data_json="{}",
            preset_id="commercial-clean", editable=True,
        )
        assert result.get("ok") is True, result
        html = result["html"]
        assert 'position:sticky;top:0' in html
        assert 'position:fixed;top:0' not in html
        assert 'height:50px' not in html
        assert '.body-lines {' in html
        assert 'text-indent: 0;' in html
        assert '<p class="body body-lines">' in html
        assert '<p class="body">' in html


class TestJsonRpc:
    def test_initialize_negotiates_supported_version_and_falls_back(self, mcp):
        ok = _rpc(mcp, 1, "initialize", {"protocolVersion": "2025-03-26"})
        assert ok["id"] == 1 and ok["result"]["protocolVersion"] == "2025-03-26"
        assert ok["result"]["capabilities"] == {"tools": {"listChanged": False}}
        assert ok["result"]["serverInfo"]["name"] == "announcement-skill"
        assert ok["result"]["serverInfo"]["version"] == mcp.VERSION
        assert "check_environment" in ok["result"]["instructions"]
        fallback = _rpc(mcp, 2, "initialize", {"protocolVersion": "1999-01-01"})
        assert fallback["result"]["protocolVersion"] == mcp.PROTOCOL_VERSION

    def test_notification_is_silent_and_unknown_method_is_jsonrpc_error(self, mcp):
        assert mcp.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
        bad = _rpc(mcp, 9, "no/such/method", {})
        assert bad["error"]["code"] == -32601
        invalid = mcp.handle_message({"jsonrpc": "1.0", "id": 1, "method": "ping"})
        assert invalid["error"]["code"] == -32600

    def test_tools_list_and_tools_call_shapes(self, mcp):
        listed = _rpc(mcp, 3, "tools/list", {})
        tools = listed["result"]["tools"]
        assert len(tools) == 28 and tools[0]["inputSchema"]["type"] == "object"
        called = _rpc(mcp, 4, "tools/call", {"name": "list_style_presets", "arguments": {}})
        assert "result" in called and "error" not in called
        block = called["result"]
        assert block["isError"] is False
        assert block["content"][0]["type"] == "text"
        assert json.loads(block["content"][0]["text"]) == block["structuredContent"]
        assert block["structuredContent"].get("ok") is not False

    def test_invalid_tool_call_becomes_invalid_params(self, mcp):
        unknown = _rpc(mcp, 5, "tools/call", {"name": "no_such_tool", "arguments": {}})
        assert unknown["error"]["code"] == -32602
        extra = _rpc(mcp, 6, "tools/call", {"name": "list_style_presets", "arguments": {"x": 1}})
        assert extra["error"]["code"] == -32602 and "Invalid arguments" in extra["error"]["message"]
        missing = _rpc(mcp, 7, "tools/call", {"name": "generate_announcement", "arguments": {}})
        assert missing["error"]["code"] == -32602 and "missing required" in missing["error"]["message"]

    def test_stdio_loop_answers_newline_delimited_messages_until_eof(self, mcp):
        incoming = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_style_presets", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "no/such/method"},
        ]
        payload = "\n".join(json.dumps(x, ensure_ascii=False) for x in incoming) + "\nnot json\n"
        out = io.BytesIO()
        rc = mcp.serve_stdio(io.BytesIO(payload.encode("utf-8")), out)
        assert rc == 0
        replies = [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines()]
        assert [r.get("id") for r in replies] == [1, 2, 3, 4, 5, None]
        assert replies[1]["result"] == {}
        assert len(replies[2]["result"]["tools"]) == 28
        assert replies[3]["result"]["isError"] is False
        assert replies[4]["error"]["code"] == -32601
        assert replies[5]["error"]["code"] == -32700