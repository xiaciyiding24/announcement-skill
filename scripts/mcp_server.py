#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
announcement-skill MCP Server (stdio)
=====================================
把本技能的公告/合同 生成·搜索·解析·审核·对比·库管理 能力封装为 MCP 工具，
供支持 Model Context Protocol 的 agent 直接以工具形式调用。

设计原则
--------
- 零密钥核心优先：确定性规则引擎、本地模板生成、免 Key 公开源搜索为核心工具；
  需要重依赖（fitz/paddleocr/requests/docx/playwright）或 API Key 的能力做成"按需"，
  依赖缺失时优雅降级返回结构化错误，绝不崩溃、绝不阻塞其余工具。
- 懒加载：每个工具在函数体内 import 对应脚本模块，某个可选依赖缺失只影响该工具。
- stdout 静默：底层审核/抓取脚本大量 print 报告，stdio MCP 通道占用 stdout，
  所有委托调用一律用 _silent() 捕获 stdout/stderr，只回传结构化 JSON。

启动
----
    python scripts/mcp_server.py            # 以 stdio 协议启动（内置协议实现，零依赖）
    python scripts/mcp_server.py check      # 自检（不依赖 mcp 包）
    python scripts/mcp_server.py --sdk       # 可选：改用已安装的 mcp SDK 启动
"""
from __future__ import annotations

import contextlib
import io
import inspect
import json
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

VERSION = "1.6.0"


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
@contextlib.contextmanager
def _silent():
    """委托调用底层脚本时吞掉其 print 输出（stdio MCP 通道保护）。"""
    buf = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stdout, sys.stderr = old_out, old_err


def _load_json_arg(data_json: str) -> dict:
    """把 MCP 传入的字符串参数解析为 dict；空串视为 {}。"""
    if not data_json or not data_json.strip():
        return {}
    parsed = json.loads(data_json)
    if not isinstance(parsed, dict):
        raise ValueError("data_json 顶层必须是 JSON object")
    return parsed


def _dep_hint(module: str, pip_name: str) -> str:
    return f"缺少依赖 {module}（可选增强能力），安装：pip install {pip_name}"


def _redact(text: str) -> str:
    """把错误文本里的本机绝对路径换成占位符。

    底层 load_preset/load_template 的 FileNotFoundError 自带完整路径，直接进工具结果
    等于把用户目录结构回传给远端模型；占位符足够定位问题。
    """
    s = str(text)
    home = str(Path.home())
    if home and home in s:
        s = s.replace(home, "<HOME>")
    return s.replace(str(SKILL_DIR), "<SKILL_DIR>")


def _missing(err: Exception, hint: str = "") -> dict:
    out = {"error": _redact(err), "ok": False}
    if hint:
        out["hint"] = hint
    return out


def _tmp(suffix: str = ".json") -> str:
    fd, path = tempfile.mkstemp(suffix=suffix, prefix="annmcp_")
    os.close(fd)
    return path


def _read_tmp(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# ===========================================================================
# (A) 生成
# ===========================================================================
def list_announcement_templates(institution: str = "", ann_type: str = "") -> dict:
    """列出本地公告模板（可按机构类型/公告类型过滤）。"""
    try:
        import chat_generate as cg
        items = cg.list_templates(institution or None, ann_type or None)
        return {"count": len(items), "templates": items}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def list_contract_templates(contract_type: str = "") -> dict:
    """列出本地合同模板（可按合同类型过滤）。"""
    try:
        import chat_generate_contract as cgc
        items = cgc.list_templates(contract_type or None)
        return {"count": len(items), "templates": items}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def generate_announcement(template_id: str, data_json: str = "{}") -> dict:
    """按模板 id + 字段数据生成公告 Markdown，并报告缺失必填字段与残留占位符。"""
    try:
        import chat_generate as cg
        tpl = cg.find_template(template_id)
        if not tpl:
            return _missing(ValueError(f"未找到模板: {template_id}"))
        data = _load_json_arg(data_json)
        missing = cg.validate_data(tpl, data)
        md = cg.generate_markdown(tpl, data)
        unfilled = cg.find_unfilled_placeholders(md)
        return {"ok": not missing and not unfilled, "template_id": template_id,
                "name": tpl.get("name_cn") or tpl.get("name", ""),
                "missing_fields": missing, "unfilled_placeholders": unfilled,
                "markdown": md}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def generate_contract(template_id: str, data_json: str = "{}") -> dict:
    """按合同模板 id + 字段数据生成合同 Markdown，并校验必填字段是否齐全。"""
    try:
        import chat_generate_contract as cgc
        tpl = cgc.find_template(template_id)
        if not tpl:
            return _missing(ValueError(f"未找到合同模板: {template_id}"))
        data = _load_json_arg(data_json)
        missing = cgc.validate_data(tpl, data)
        md = cgc.generate_markdown(tpl, data)
        return {"ok": not missing, "template_id": template_id,
                "name": tpl.get("name_cn") or tpl.get("name", ""),
                "missing_fields": missing, "markdown": md}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def preview_announcement_markdown(template_id: str, data_json: str = "{}") -> dict:
    """用模板与数据渲染公告 Markdown 预览（走 preview 渲染器）。"""
    try:
        import render_markdown_preview as rmp
        tpl = rmp.load_template(template_id)
        data = _load_json_arg(data_json)
        with _silent():
            md = rmp.render_markdown(tpl, data)
        return {"ok": True, "markdown": md}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def preview_announcement_html(template_id: str, data_json: str = "{}",
                              preset_id: str = "listed-disclosure",
                              editable: bool = False) -> dict:
    """用模板+数据+风格预设渲染可预览的完整 HTML。"""
    try:
        import render_html_preview as rhp
        tpl = rhp.load_template(template_id)
        data = _load_json_arg(data_json)
        preset = rhp.load_preset(preset_id)
        registry = rhp.load_font_registry()
        with _silent():
            html = rhp.render_html(tpl, data, preset, registry, editable)
        return {"ok": True, "html": html}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def export_docx(markdown: str = "", template_id: str = "",
                 data_json: str = "{}", output_path: str = "",
                 preset_id: str = "listed-disclosure") -> dict:
    """把 Markdown（直接给定或由模板+数据生成）导出为 .docx 文件。需 python-docx。"""
    try:
        md = markdown
        if not md and template_id:
            import chat_generate as cg
            tpl = cg.find_template(template_id)
            if not tpl:
                return _missing(ValueError(f"未找到模板: {template_id}"))
            md = cg.generate_markdown(tpl, _load_json_arg(data_json))
        if not md:
            return _missing(ValueError("需提供 markdown 或 template_id+data_json"))
        if not output_path:
            # 落在系统临时目录而不是 <SKILL_DIR>/output：技能包目录里生成 .docx 会把
            # 二进制产物带进上传包；文件名用内容摘要而非 hash(md)（后者随 PYTHONHASHSEED 变）。
            import hashlib
            from _paths import safe_name
            out_dir = Path(tempfile.gettempdir()) / "announcement-skill"
            out_dir.mkdir(exist_ok=True)
            stem = safe_name(template_id, fallback="announcement") if template_id else "announcement"
            digest = hashlib.sha1(md.encode("utf-8")).hexdigest()[:10]
            output_path = str(out_dir / f"{stem}_{digest}.docx")
        import markdown_to_docx as m2d
        with _silent():
            written = m2d.markdown_to_docx(md, output_path, preset_id)
        return {"ok": True, "docx_path": written}
    except ImportError as e:
        return _missing(e, _dep_hint("python-docx", "python-docx"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ===========================================================================
# (B) 搜索 / 抓取
# ===========================================================================
def search_announcement(query: str = "", stock: str = "", category: str = "",
                        source: str = "auto", limit: int = 10) -> dict:
    """搜索公开公告。source: auto(免Key优先降级)/cninfo/opencli/mxsearch(需 MX_APIKEY)。"""
    try:
        import search_announcement as sa
        with _silent():
            if source == "cninfo":
                results = sa.search_cninfo(stock, query, category, limit)
            elif source == "mxsearch":
                results = sa.search_mxsearch(query, limit)
            elif source == "opencli":
                results = sa.search_opencli(query, limit)
            else:
                results = sa.search_fallback(query, stock, category, limit)
        return {"ok": True, "source": source, "count": len(results), "results": results}
    except ImportError as e:
        return _missing(e, _dep_hint("requests", "requests"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def search_contract(query: str = "", source: str = "auto",
                    contract_type: str = "", limit: int = 10) -> dict:
    """搜索合同范本/条款参考。source: auto/market/association/court/local(离线)。"""
    try:
        import search_contract as sc
        with _silent():
            results = sc.search_contracts(query, source, contract_type or None, limit)
        return {"ok": True, "source": source, "count": len(results), "results": results}
    except ImportError as e:
        return _missing(e, _dep_hint("requests", "requests"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def crawl_announcement_page(url: str, download_pdf_path: str = "") -> dict:
    """抓取公告网页，返回结构化正文/表格/链接。需 requests+bs4+lxml。"""
    try:
        import crawl_announcement as ca
        with _silent():
            return ca.crawl(url, download_pdf_path)
    except ImportError as e:
        return _missing(e, _dep_hint("beautifulsoup4/lxml", "beautifulsoup4 lxml"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def classify_announcement(title: str, content: str = "") -> dict:
    """按标题与正文自动判定公告分类（确定性规则）。"""
    try:
        import batch_crawl_institution as bci
        key = bci.classify_announcement(title, content)
        return {"ok": True, "category": key, "name": bci.get_category_name(key)}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ===========================================================================
# (C) 解析 / OCR
# ===========================================================================
def parse_pdf_document(input_path: str, ocr_lang: str = "ch", dpi: int = 200) -> dict:
    """解析 PDF（文本层 + 表格 + 必要时 OCR），返回统一结构化字段。需 PyMuPDF/pdfplumber/paddleocr。"""
    try:
        import parse_pdf as pp
        with _silent():
            return pp.parse_pdf(input_path, ocr_lang, dpi)
    except ImportError as e:
        return _missing(e, _dep_hint("PyMuPDF/pdfplumber/paddleocr",
                                     "PyMuPDF pdfplumber paddleocr"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def ocr_image_document(input_path: str, lang: str = "ch",
                        gpt_fallback: bool = False) -> dict:
    """识别图片公告（PaddleOCR 为主，可选 GPT-4o vision 兜底）。"""
    try:
        import ocr_image as oi
        with _silent():
            return oi.ocr_image(input_path, lang, gpt_fallback)
    except ImportError as e:
        return _missing(e, _dep_hint("paddleocr/Pillow", "paddleocr Pillow"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def convert_to_pdf(input_path: str, output_path: str = "") -> dict:
    """把 .html 或 .docx 转为 PDF（优先 Playwright，备选 LibreOffice）。"""
    try:
        src = Path(input_path)
        if not src.exists():
            return _missing(FileNotFoundError(f"文件不存在: {input_path}"))
        if not output_path:
            output_path = str(src.with_suffix(".pdf"))
        suffix = src.suffix.lower()
        with _silent():
            if suffix in (".html", ".htm"):
                import html_to_pdf as h2p
                ok = h2p.convert_with_playwright(str(src), output_path)
                engine = "playwright"
                if not ok:
                    ok = h2p.convert_with_libreoffice(str(src), output_path)
                    engine = "libreoffice"
            elif suffix == ".docx":
                import convert_pdf as cp
                soffice = cp.find_libreoffice()
                if not soffice:
                    return _missing(RuntimeError("未检测到 LibreOffice，无法转 PDF"))
                ok = cp.convert_with_libreoffice(str(src), output_path, soffice)
                engine = "libreoffice"
            else:
                return _missing(ValueError(f"不支持的转换格式: {suffix}"))
        if ok and Path(output_path).exists():
            return {"ok": True, "engine": engine, "pdf_path": output_path}
        return _missing(RuntimeError("转换失败，请检查 Playwright/LibreOffice 是否可用"))
    except ImportError as e:
        return _missing(e, _dep_hint("playwright", "playwright"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ===========================================================================
# (D) 审核 / 风险
# ===========================================================================
def audit_announcement(input_path: str, template_id: str = "", institution: str = "",
                       data_path: str = "", preset_id: str = "",
                       use_custom_rules: bool = True, offline: bool = True) -> dict:
    """对公告文件（.md/.txt/.json/.docx/.pdf）跑确定性合规审核，返回结构化问题清单+统计+结论。"""
    tmp = _tmp()
    try:
        import audit_announcement as aa
        argv = ["--input", input_path, "--output", tmp]
        if template_id:
            argv += ["--template", template_id]
        if institution:
            argv += ["--institution", institution]
        if data_path:
            argv += ["--data", data_path]
        if preset_id:
            argv += ["--preset", preset_id]
        if not use_custom_rules:
            argv += ["--no-custom-rules"]
        if offline:
            argv += ["--offline"]
        with _silent():
            aa.main(argv)
        payload = json.loads(_read_tmp(tmp))
        payload["ok"] = payload.get("统计", {}).get("错误", 0) == 0
        return payload
    except SystemExit as e:  # main() 遇参数错误会 SystemExit
        return _missing(RuntimeError(f"审核参数/文件错误: {e}"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def audit_contract_document(input_path: str, template_id: str = "",
                            contract_type: str = "", data_path: str = "",
                            use_custom_rules: bool = True) -> dict:
    """对合同文件跑确定性审核，返回结构化问题清单+统计+结论。"""
    tmp = _tmp()
    try:
        import audit_contract as ac
        with _silent():
            code = ac.audit_contract(
                input_path, template_id or None, contract_type or None,
                data_path or None, None, not use_custom_rules, tmp, None, None)
        if not Path(tmp).exists():
            return _missing(RuntimeError(f"合同审核未生成报告，退出码 {code}"))
        payload = json.loads(_read_tmp(tmp))
        payload["ok"] = code == 0
        payload["exit_code"] = code
        return payload
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def audit_document_format(input_path: str, preset_id: str = "") -> dict:
    """检查文档格式质量（字体字号一致性/乱码/空段落等），返回文本预览+格式问题清单。"""
    try:
        import audit_document as ad
        with _silent():
            text, issues, meta = ad.extract_text_and_issues(input_path, preset_id or None)
        return {"ok": True, "text_length": len(text),
                "text_preview": text[:2000], "issues": issues, "meta": meta}
    except ImportError as e:
        return _missing(e, _dep_hint("python-docx/PyMuPDF", "python-docx PyMuPDF"))
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def analyze_contract_risk(text: str = "", file_path: str = "",
                          template_id: str = "") -> dict:
    """合同综合风险分析：风险评分/等级+缺失条款/权责失衡/法律合规/财务/履约/争议 六维。"""
    try:
        if not text and file_path:
            import contract_diff as cd
            text = cd.load_file(Path(file_path))
        if not text:
            return _missing(ValueError("需提供 text 或 file_path"))
        import contract_risk_analysis as cra
        return cra.analyze_contract_risk(text, template_id or None)
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def compare_contracts(text1: str = "", text2: str = "",
                      file1: str = "", file2: str = "") -> dict:
    """对比两份合同，返回相似度、条款差异与关键要素差异。"""
    try:
        import contract_diff as cd
        t1 = text1 or (cd.load_file(Path(file1)) if file1 else "")
        t2 = text2 or (cd.load_file(Path(file2)) if file2 else "")
        if not t1 or not t2:
            return _missing(ValueError("需提供 text1/text2 或 file1/file2"))
        report = cd.compare_contracts(t1, t2)
        summary_text = cd.generate_diff_report(report)
        return {"ok": True, "report": report, "summary_text": summary_text}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ===========================================================================
# (E) 规则 / 库 / 字体
# ===========================================================================
def list_custom_rules(institution: str = "") -> dict:
    """列出自定义审核规则库（rules/custom-rules.json），可按机构过滤。"""
    try:
        import manage_audit_rules as mar
        store = mar.load_store()
        rules = store.get("rules", []) if isinstance(store, dict) else store
        if institution and isinstance(rules, list):
            rules = [r for r in rules
                     if institution in (r.get("institution", "") or "")]
        return {"count": len(rules) if isinstance(rules, list) else 0,
                "rules": rules, "store_keys": list(store.keys()) if isinstance(store, dict) else []}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def library_statistics() -> dict:
    """模板库统计（SQLite 索引：模板数/分类分布/来源等）。"""
    conn = None
    try:
        import manage_library as ml
        conn = ml.init_db()
        return ml.stats(conn)
    except Exception as e:  # noqa: BLE001
        return _missing(e)
    finally:
        if conn is not None:
            conn.close()


def import_zip_archive(zip_path: str, institution: str = "", max_files: int = 0,
                       learn_templates: bool = True) -> dict:
    """批量导入公告 ZIP（解压→解析→分类→入库→模板候选），返回导入汇总报告。"""
    try:
        import batch_import_zip as bz
        from types import SimpleNamespace
        if not zip_path or not Path(zip_path).exists():
            return _missing(ValueError(f"ZIP 不存在: {zip_path}"))
        report_path = _tmp(".json")
        args = SimpleNamespace(zip=zip_path, institution=institution,
                               max=int(max_files or 0),
                               learn_templates=bool(learn_templates),
                               output=report_path)
        with _silent():
            rc = bz.cmd_import(args)
        report = {}
        if Path(report_path).exists():
            text = _read_tmp(report_path)
            report = json.loads(text) if text.strip() else {}
        report["ok"] = rc == 0
        return report
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def learn_template(parsed_json: str = "", parsed_path: str = "",
                   institution: str = "") -> dict:
    """从公告解析结果（JSON 文本或文件路径）学习模板结构，生成待确认的模板建议。"""
    try:
        import learning_engine as le
        from types import SimpleNamespace
        if parsed_path:
            raw = Path(parsed_path).read_text(encoding="utf-8")
        else:
            raw = parsed_json
        if not raw or not raw.strip():
            return _missing(ValueError("需提供 parsed_json 或 parsed_path"))
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return _missing(ValueError("解析结果顶层必须是 JSON object"))
        tmp_path = _tmp(".json")
        Path(tmp_path).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            with _silent():
                result = le.cmd_learn_template(
                    SimpleNamespace(parsed=tmp_path, institution=institution),
                    return_suggestion=True)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return result if isinstance(result, dict) else {"ok": result == 0}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def validate_templates(template_id: str = "") -> dict:
    """校验模板结构（公告用 _schema.json，合同用 _contracts-schema.json），可只校验一个模板。"""
    try:
        import manage_templates as mt
        ann_schema = mt._load_schema(False)
        contract_schema = mt._load_schema(True)
        if ann_schema is None and contract_schema is None:
            return {"ok": False, "error": "未找到 Schema 文件"}
        if template_id:
            target = mt._find_template(template_id)
            if target is None:
                return _missing(ValueError(f"模板未找到: {template_id}"))
            targets = [target]
        else:
            targets = [p for p in sorted(mt.TEMPLATES_DIR.rglob("*.json"))
                       if not p.name.startswith("_")]
        results, errors = [], []
        for p in targets:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(d, dict):
                    raise ValueError("顶层不是 object")
                schema = contract_schema if mt._is_contract(p, d) else ann_schema
                errs = mt._validate_template(d, schema) if schema else []
            except (OSError, ValueError) as e:
                errs = [str(e)]
            results.append({"file": p.name, "ok": not errs})
            if errs:
                errors.append({"file": p.name, "errors": errs})
        payload = {"ok": not errors, "total": len(results),
                   "passed": len(results) - len(errors), "failed": errors}
        if template_id:
            payload["results"] = results
        return payload
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def export_library(output_path: str, institution: str = "", ann_type: str = "",
                   preset: str = "", export_format: str = "zip") -> dict:
    """导出模板库为 ZIP（模板+预设+Schema+索引）或 Excel 索引，自动建立缺失索引。"""
    try:
        import export_library as el
        if not output_path or not output_path.strip():
            return _missing(ValueError("需提供 output_path"))
        with _silent():
            conn = el._ensure_index()
        if conn is None:
            return _missing(RuntimeError("模板索引建立失败"))
        try:
            with _silent():
                rows = el.query_templates(conn, institution or "",
                                          ann_type or "", preset or "")
        finally:
            conn.close()
        if not rows:
            return {"ok": False, "count": 0, "error": "没有符合条件的模板"}
        fmt = (export_format or "").lower()
        if fmt == "xlsx" or output_path.lower().endswith(".xlsx"):
            with _silent():
                ok = el.export_excel(rows, output_path)
            return {"ok": bool(ok), "count": len(rows),
                    "output": output_path, "format": "xlsx"}
        with _silent():
            el.export_zip(rows, output_path)
        return {"ok": True, "count": len(rows), "output": output_path,
                "format": "zip", "size_bytes": Path(output_path).stat().st_size}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def resolve_font(requested: str) -> dict:
    """把请求的字体名解析为 docx 可用的中英文字体配置，并给出系统字体登记情况。"""
    try:
        import font_registry as fr
        return {"ok": True, "requested": requested,
                "resolved": fr.resolve_for_docx(requested)}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


def list_style_presets() -> dict:
    """列出可用风格预设（presets/ 下的字体字号版式方案）。"""
    try:
        presets = []
        for p in sorted((SKILL_DIR / "presets").glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            presets.append({
                "id": p.stem,
                "name": data.get("name_cn") or data.get("name") or p.stem,
            })
        return {"count": len(presets), "presets": presets}
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ===========================================================================
# (F) 环境自检
# ===========================================================================
MCP_PY_DEPS = (
    "requests", "bs4", "lxml", "httpx", "openpyxl", "docx", "PIL",
    "fitz", "pdfplumber", "paddleocr", "pytesseract", "playwright", "openai",
)
MCP_SYS_PY311_DEPS = ("fitz", "pdfplumber", "paddleocr", "pytesseract", "playwright", "PIL")


def check_environment() -> dict:
    """探测运行环境与可选能力就绪度。

    ok 只表示内置 MCP 基础运行时可用（本工具能执行），不代表可选依赖齐全；
    各能力的依赖探测见 capabilities（import 探测，不是端到端实测）。
    """
    try:
        import platform
        import env_check as ec
        py_default, py311 = ec.find_python()
        current_deps = ec.check_py_deps(py_default or "", list(MCP_PY_DEPS))
        sys311_deps = ec.check_py_deps(py311 or "", list(MCP_SYS_PY311_DEPS))
        report = {
            "skill_dir": str(SKILL_DIR),
            "python": {
                "default": py_default,
                "version": platform.python_version(),
                "system_py311": py311,
                "dependencies": current_deps,
                "system_py311_dependencies": sys311_deps,
            },
        }
        for fn_name in ("check_fonts", "check_libreoffice", "check_tesseract",
                        "check_node_docx", "check_env_vars"):
            fn = getattr(ec, fn_name, None)
            if fn is None:
                continue
            key = fn_name.replace("check_", "")
            try:
                with _silent():
                    report[key] = fn()
            except Exception as inner:  # noqa: BLE001
                report[key] = {"error": str(inner)}

        def missing_for(names):
            return [name for name in names if not current_deps.get(name)]

        def capability(ready, missing, note=""):
            item = {"ready": bool(ready), "missing": list(missing)}
            if note:
                item["note"] = note
            return item

        env_vars = report.get("env_vars") or {}
        ocr_cloud = bool(current_deps.get("PIL") and current_deps.get("openai")
                         and env_vars.get("OPENAI_API_KEY"))
        ocr_ready = bool(current_deps.get("PIL") and (current_deps.get("paddleocr") or ocr_cloud))
        ocr_missing = []
        if not current_deps.get("PIL"):
            ocr_missing.append("PIL")
        if not ocr_ready:
            ocr_missing.append("paddleocr")
        libreoffice_ready = bool(report.get("libreoffice"))
        sys311_playwright = bool(py311 and sys311_deps.get("playwright"))
        pdf_export_ready = libreoffice_ready or sys311_playwright
        pdf_export_missing = [] if pdf_export_ready else ["LibreOffice or system_py311 playwright"]
        report["capabilities"] = {
            "core_draft_preview_audit": capability(report.get("skill_dir") is not None, []),
            "docx_export": capability(
                not missing_for(("docx",)), missing_for(("docx",)),
                "Word 导出走 python-docx；node_docx 只是旧 CLI 自检项。"),
            "public_search_and_crawl": capability(
                not missing_for(("requests", "bs4", "lxml")),
                missing_for(("requests", "bs4", "lxml"))),
            "pdf_parse": capability(
                not missing_for(("fitz", "pdfplumber")),
                missing_for(("fitz", "pdfplumber")),
                "ready 表示可解析带文本层的 PDF；扫描页另需 paddleocr。"),
            "image_ocr": capability(
                ocr_ready, ocr_missing,
                "默认用本地 PaddleOCR；缺本地依赖时仅在用户同意并配置 OPENAI_API_KEY 后可用 gpt_fallback=True。"),
            "pdf_export": capability(
                pdf_export_ready, pdf_export_missing,
                "有 LibreOffice 或系统 Python 3.11 能 import playwright 即记为 ready；未探测 Chromium 二进制。"),
        }
        report["ok"] = bool(py_default)
        report["ok_scope"] = "basic_runtime_only"
        report["readiness_note"] = (
            "ok 只表示内置 MCP 基础运行时可用，不代表可选依赖已经齐全；"
            "capabilities.ready 汇总当前解释器的 import 探测结果（不是端到端实测）。")
        return report
    except Exception as e:  # noqa: BLE001
        return _missing(e)


# ---------------------------------------------------------------------------
# 工具注册表
# ---------------------------------------------------------------------------
TOOL_DEFS = [
    ("list_announcement_templates", list_announcement_templates),
    ("list_contract_templates", list_contract_templates),
    ("generate_announcement", generate_announcement),
    ("generate_contract", generate_contract),
    ("preview_announcement_markdown", preview_announcement_markdown),
    ("preview_announcement_html", preview_announcement_html),
    ("export_docx", export_docx),
    ("search_announcement", search_announcement),
    ("search_contract", search_contract),
    ("crawl_announcement_page", crawl_announcement_page),
    ("classify_announcement", classify_announcement),
    ("parse_pdf_document", parse_pdf_document),
    ("ocr_image_document", ocr_image_document),
    ("convert_to_pdf", convert_to_pdf),
    ("audit_announcement", audit_announcement),
    ("audit_contract_document", audit_contract_document),
    ("audit_document_format", audit_document_format),
    ("analyze_contract_risk", analyze_contract_risk),
    ("compare_contracts", compare_contracts),
    ("list_custom_rules", list_custom_rules),
    ("library_statistics", library_statistics),
    ("import_zip_archive", import_zip_archive),
    ("learn_template", learn_template),
    ("validate_templates", validate_templates),
    ("export_library", export_library),
    ("resolve_font", resolve_font),
    ("list_style_presets", list_style_presets),
    ("check_environment", check_environment),
]

TOOL_NAMES = [name for name, _ in TOOL_DEFS]
TOOL_COUNT = len(TOOL_DEFS)


def _json_type(annotation) -> str:
    """把函数类型注解映射为 JSON Schema 的 type（本文件只用内置标量类型）。"""
    if annotation is inspect.Parameter.empty:
        return "string"
    name = annotation.strip() if isinstance(annotation, str) else getattr(annotation, "__name__", str(annotation))
    return {"str": "string", "int": "integer", "bool": "boolean", "float": "number"}.get(name, "string")


def tool_input_schema(fn) -> dict:
    """从函数签名派生 MCP inputSchema（单一事实源，避免手写 schema 漂移）。"""
    properties = {}
    required = []
    for p in inspect.signature(fn).parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        spec = {"type": _json_type(p.annotation)}
        if p.default is inspect.Parameter.empty:
            required.append(p.name)
        elif isinstance(p.default, (str, int, float, bool)):
            spec["default"] = p.default
        properties[p.name] = spec
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def tool_definition(name: str, fn) -> dict:
    """单条 tools/list 条目：名称、完整说明和输入 schema。"""
    return {
        "name": name,
        "description": (fn.__doc__ or name).strip(),
        "inputSchema": tool_input_schema(fn),
    }


def list_tool_definitions() -> list:
    """所有可发现工具的 MCP 定义。"""
    return [tool_definition(name, fn) for name, fn in TOOL_DEFS]


TOOL_BY_NAME = dict(TOOL_DEFS)


class ToolArgumentError(ValueError):
    """tools/call 的参数不合签名时抛出（属于协议层 Invalid Params）。"""


def _validate_arguments(name: str, arguments) -> dict:
    """严格校验参数名/缺失项/JSON 标量类型，避免把错误参数静默喂给工具。"""
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolArgumentError("arguments must be a JSON object")
    fn = TOOL_BY_NAME[name]
    schema = tool_input_schema(fn)
    props = schema["properties"]
    unknown = sorted(set(arguments) - set(props))
    if unknown:
        raise ToolArgumentError(f"unknown argument(s): {', '.join(unknown)}")
    missing = [k for k in schema.get("required", []) if k not in arguments]
    if missing:
        raise ToolArgumentError(f"missing required argument(s): {', '.join(missing)}")
    clean = {}
    for key, value in arguments.items():
        expected = props[key]["type"]
        ok = True
        if expected == "string":
            ok = isinstance(value, str)
        elif expected == "integer":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "boolean":
            ok = isinstance(value, bool)
        elif expected == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not ok:
            raise ToolArgumentError(f"argument {key!r} must be of type {expected}")
        clean[key] = value
    return clean


def call_tool(name: str, arguments=None):
    """按名称调用一个已注册工具，返回 (结构化结果, 是否工具级失败)。

    参数形状错误由调用方转为 JSON-RPC -32602；工具内部的业务/依赖错误则作为
    isError: true 的 CallToolResult 返回，模型可读到 error 并据此重试。
    """
    if name not in TOOL_BY_NAME:
        raise KeyError(name)
    clean = _validate_arguments(name, arguments)
    fn = TOOL_BY_NAME[name]
    try:
        with _silent():
            result = fn(**clean)
    except Exception as e:  # noqa: BLE001 - 工具失败也必须回一个结构化结果
        result = {"ok": False, "error": _redact(e)}
    if not isinstance(result, dict):
        result = {"ok": True, "result": result}
    is_error = result.get("ok") is False or bool(result.get("error"))
    return result, is_error


# ---------------------------------------------------------------------------
# 内置 stdio MCP（JSON-RPC 2.0，换行分隔）。不依赖 mcp SDK，装好插件即可用。
# ---------------------------------------------------------------------------
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INSTRUCTIONS = (
    "Announcement & Contract Generator (announcement-skill): draft announcements, disclosures, "
    "official documents and contracts from 93 local templates; search public sources; parse "
    "PDF/image documents; run deterministic compliance audits, six-dimension contract risk "
    "analysis and clause comparison; manage templates. Start with check_environment, then "
    "list_announcement_templates / list_contract_templates to find template_id. Core generation "
    "and auditing work offline without an API key; OCR, PDF conversion, search and DOCX export "
    "may need optional local dependencies and return an actionable error when missing. Output is "
    "a reviewable draft, not legal advice. 中文：先调用 check_environment，再按需调用模板、审核、"
    "对比等工具；核心流程免 API Key，缺少可选依赖时结果里会说明安装方法。"
)


def _rpc_error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": str(message)}}


def _rpc_result(msg_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _initialize_result(params: dict) -> dict:
    requested = params.get("protocolVersion") if isinstance(params, dict) else None
    version = requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "announcement-skill", "version": VERSION},
        "instructions": SERVER_INSTRUCTIONS,
    }


def handle_message(message):
    """处理一条 JSON-RPC 消息；通知返回 None（stdio 上永不回应通知）。"""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")
    msg_id = message.get("id")
    has_id = "id" in message
    method = message.get("method")
    if not isinstance(method, str):
        # 客户端对服务端请求的响应（本服务不发请求），忽略即可。
        return None if not has_id else _rpc_error(msg_id, -32600, "Invalid Request: missing method")
    if not has_id:
        return None  # notifications/initialized、notifications/cancelled 等无需回应

    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(msg_id, -32602, "Invalid params: must be an object")

    if method == "initialize":
        return _rpc_result(msg_id, _initialize_result(params))
    if method == "ping":
        return _rpc_result(msg_id, {})
    if method == "tools/list":
        return _rpc_result(msg_id, {"tools": list_tool_definitions()})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOL_BY_NAME:
            return _rpc_error(msg_id, -32602, f"Unknown tool: {name}")
        try:
            result, is_error = call_tool(name, params.get("arguments"))
        except ToolArgumentError as e:
            return _rpc_error(msg_id, -32602, f"Invalid arguments: {e}")
        return _rpc_result(msg_id, {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}],
            "structuredContent": result,
            "isError": bool(is_error),
        })
    if method in ("resources/list", "resources/templates/list"):
        return _rpc_result(msg_id, {"resources": []} if method == "resources/list" else {"resourceTemplates": []})
    if method == "prompts/list":
        return _rpc_result(msg_id, {"prompts": []})
    return _rpc_error(msg_id, -32601, f"Method not found: {method}")


def serve_stdio(stream_in=None, stream_out=None) -> int:
    """读换行分隔的 JSON-RPC 消息并逐条回应，直到 stdin EOF。"""
    stream_in = stream_in if stream_in is not None else sys.stdin.buffer
    stream_out = stream_out if stream_out is not None else sys.stdout.buffer
    while True:
        raw = stream_in.readline()
        if not raw:
            return 0
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        raw = raw.lstrip("\ufeff")  # Windows 管道可能带 BOM
        if not raw.strip():
            continue
        try:
            message = json.loads(raw)
        except json.JSONDecodeError as e:
            response = _rpc_error(None, -32700, f"Parse error: {e}")
        else:
            try:
                response = handle_message(message)
            except Exception as e:  # noqa: BLE001 - 协议循环不可因单条消息倒下
                response = _rpc_error(message.get("id") if isinstance(message, dict) else None,
                                      -32603, f"Internal error: {_redact(e)}")
        if response is not None:
            stream_out.write((json.dumps(response, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
            stream_out.flush()


def _mcp_sdk_server_class():
    """mcp 2.x 把 FastMCP 改名为 MCPServer；1.x 仍用 FastMCP。两者都兼容。"""
    try:
        from mcp.server.mcpserver import MCPServer
        return MCPServer
    except Exception:
        from mcp.server.fastmcp import FastMCP
        return FastMCP


def build_server():
    """可选 SDK 路径：创建已注册全部工具的 MCP server（需要 pip install mcp）。"""
    server_class = _mcp_sdk_server_class()
    server = server_class("announcement-skill")
    for name, fn in TOOL_DEFS:
        server.add_tool(fn, name=name, description=(fn.__doc__ or name).strip())
    return server


def self_check() -> dict:
    """不依赖 mcp 包的自检：工具数量、底层能力模块可导入性、SDK 可用性。"""
    result = {"version": VERSION, "tool_count": TOOL_COUNT, "tools": TOOL_NAMES,
              "transport": "stdio", "protocol": PROTOCOL_VERSION,
              "server_mode": "builtin", "mcp_available": False, "module_import": {}}
    try:
        server_class = _mcp_sdk_server_class()
        result["mcp_available"] = True
        result["mcp_sdk"] = server_class.__name__
    except Exception as e:  # noqa: BLE001
        result["mcp_error"] = _redact(e)
    for mod in ("chat_generate", "chat_generate_contract", "contract_diff",
                "contract_risk_analysis", "audit_document", "text_quality",
                "audit_contract", "audit_announcement", "custom_rules",
                "render_html_preview", "render_markdown_preview", "manage_library",
                "manage_audit_rules", "font_registry", "batch_crawl_institution",
                "batch_import_zip", "learning_engine", "manage_templates",
                "export_library"):
        try:
            __import__(mod)
            result["module_import"][mod] = "ok"
        except Exception as e:  # noqa: BLE001
            result["module_import"][mod] = f"FAIL: {e}"
    return result


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "serve"
    if command in ("check", "--check", "-c"):
        print(json.dumps(self_check(), ensure_ascii=False, indent=2))
        return 0
    if command in ("--version", "-V"):
        print(VERSION)
        return 0
    if command in ("serve", "stdio", "mcp"):
        return serve_stdio()
    if command in ("--sdk", "sdk"):
        try:
            server = build_server()
        except Exception as e:  # noqa: BLE001
            print(f"MCP SDK 启动失败（内置模式不需要 SDK）：{_redact(e)}", file=sys.stderr)
            return 2
        server.run(transport="stdio")
        return 0
    print("用法: python scripts/mcp_server.py [serve|check|--sdk|--version]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())


# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - 不引入 logging：stdio 通道只允许 JSON-RPC，底层脚本的 print 一律由 _silent() 吞掉，
#   工具结果统一用结构化 dict 返回。
# - 注释只解释为什么（脱敏、stdout 保护、懒加载降级），不复述函数体。
