#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 公告搜索脚本。

支持 3 个数据源（自动模式按免 Key 优先降级）：
  1. cninfo:  巨潮资讯网静态 JSON API（无需 key，默认首选）
  2. opencli:  opencli eastmoney announcement / web read（无需 key，需安装 opencli）
  3. mxsearch: 东方财富妙想 API（可选增强，需 MX_APIKEY 环境变量）

用法:
  python search_announcement.py --source mxsearch --query "贵州茅台 分红"
  python search_announcement.py --source opencli --query "招商银行 年报"
  python search_announcement.py --source cninfo --stock 600519 --category annual_report
  python search_announcement.py --query "关键词"  # 自动降级链

输出: JSON 数组到 stdout，每条含 {title, url, date, source, summary}
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

try:
    import requests
except ImportError:
    print("[search] ✗ requests 未安装，请运行: pip install requests", file=sys.stderr)
    sys.exit(1)

# ============================================================================
# 源 1: mx-search (东方财富妙想 API)
# ============================================================================

MX_SEARCH_URL = "https://mkapi2.dfcfs.com/finskillshub/api/claw/news-search"


def search_mxsearch(query: str, limit: int = 10) -> list[dict]:
    """用 mx-search API 搜索公告。需 MX_APIKEY。"""
    apikey = os.environ.get("MX_APIKEY")
    if not apikey:
        print("[search][mxsearch] ✗ MX_APIKEY 未设置，跳过此源", file=sys.stderr)
        return []

    # 尝试调用 mx_search.py 脚本（如果存在），路径可用环境变量 MX_SEARCH_SCRIPT 覆盖
    # 默认探测常见路径
    _default_mx = os.environ.get("MX_SEARCH_SCRIPT", "")
    if _default_mx and not Path(_default_mx).is_absolute():
        # 绝不允许相对路径：MCP/agent 宿主的工作目录由外部决定，
        # 相对路径等于执行"当前目录下恰好叫 mx_search.py 的任意脚本"。
        print(f"[search][mxsearch] ✗ MX_SEARCH_SCRIPT 必须是绝对路径，已忽略: {_default_mx!r}",
              file=sys.stderr)
        _default_mx = ""
    if not _default_mx:
        _candidates = [
            Path.home() / ".zcode" / "skills" / "mx-search" / "mx_search.py",
        ]
        for _c in _candidates:
            if _c.exists():
                _default_mx = str(_c)
                break
    mx_script = Path(_default_mx) if _default_mx else None
    if mx_script is not None and mx_script.suffix.lower() != ".py":
        print(f"[search][mxsearch] ✗ MX_SEARCH_SCRIPT 不是 .py 脚本，已忽略: {mx_script}",
              file=sys.stderr)
        mx_script = None
    if mx_script is not None and mx_script.exists():
        try:
            r = subprocess.run(
                [sys.executable, str(mx_script), query],
                capture_output=True, text=True, timeout=30,
                encoding="utf-8", errors="replace",
            )
            if r.returncode == 0:
                # mx_search.py 输出格式可能是 txt 或 json，尝试解析
                try:
                    data = json.loads(r.stdout)
                except json.JSONDecodeError:
                    data = {"raw": r.stdout}
                results = []
                raw_items = data.get("data", data.get("items", data.get("results", []))) if isinstance(data, dict) else data
                if isinstance(raw_items, list):
                    for item in raw_items[:limit]:
                        if isinstance(item, dict):
                            results.append({
                                "title": item.get("title", item.get("announcementTitle", "")),
                                "url": item.get("url", item.get("sourceUrl", item.get("link", ""))),
                                "date": item.get("publishDate", item.get("date", item.get("announcementTime", ""))),
                                "source": "mxsearch",
                                "summary": item.get("summary", item.get("content", ""))[:200],
                            })
                if results:
                    return results
        except Exception as e:
            print(f"[search][mxsearch] mx_search.py 调用失败: {e}", file=sys.stderr)
    else:
        print(f"[search][mxsearch] 提示: 未找到本地 mx_search.py（{mx_script or '未配置'}），"
              "可用环境变量 MX_SEARCH_SCRIPT 指定绝对路径；改用直接 API 调用", file=sys.stderr)

    # 直接调 API
    try:
        headers = {"apikey": apikey, "Content-Type": "application/json"}
        body = {"query": query, "informationType": "ANNOUNCEMENT", "pageSize": limit}
        r = requests.post(MX_SEARCH_URL, json=body, headers=headers, timeout=20)
        r.raise_for_status()
        data = r.json()
        results = []
        payload = data.get("data") if isinstance(data, dict) else data
        if isinstance(payload, dict):
            items = payload.get("list") or payload.get("items") or []
        elif isinstance(payload, list):
            items = payload
        else:
            items = (data.get("list") or data.get("items") or []) if isinstance(data, dict) else []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", item.get("sourceUrl", "")),
                "date": item.get("publishDate", item.get("date", "")),
                "source": "mxsearch",
                "summary": str(item.get("summary", item.get("content", "")))[:200],
            })
        print(f"[search][mxsearch] 找到 {len(results)} 条结果", file=sys.stderr)
        return results
    except Exception as e:
        print(f"[search][mxsearch] ✗ API 调用失败: {e}", file=sys.stderr)
        return []


# ============================================================================
# 源 2: opencli
# ============================================================================

def search_opencli(query: str, limit: int = 10) -> list[dict]:
    """用 opencli eastmoney announcement 搜索。需 opencli 已安装。"""
    opencli = shutil.which("opencli")
    if not opencli:
        print("[search][opencli] ✗ opencli 未安装（npm install -g @jackwener/opencli），跳过此源", file=sys.stderr)
        return []

    try:
        # 尝试 eastmoney announcement 适配器
        r = subprocess.run(
            [opencli, "eastmoney", "announcement", "-q", query, "-f", "json", "--limit", str(limit)],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
        if r.returncode == 0 and r.stdout.strip():
            try:
                data = json.loads(r.stdout)
                items = data if isinstance(data, list) else data.get("data", data.get("items", []))
                results = []
                for item in items[:limit]:
                    if isinstance(item, dict):
                        results.append({
                            "title": item.get("title", item.get("announcementTitle", "")),
                            "url": item.get("url", item.get("link", item.get("sourceUrl", ""))),
                            "date": item.get("noticeDate", item.get("date", "")),
                            "source": "opencli-eastmoney",
                            "summary": str(item.get("summary", item.get("content", "")))[:200],
                        })
                if results:
                    print(f"[search][opencli] 找到 {len(results)} 条结果", file=sys.stderr)
                    return results
            except json.JSONDecodeError:
                pass
    except Exception as e:
        print(f"[search][opencli] eastmoney announcement 失败: {e}", file=sys.stderr)

    # 兜底：opencli web read（把搜索 URL 当网页读）
    try:
        search_url = f"https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord={quote(query)}"
        r = subprocess.run(
            [opencli, "web", "read", search_url, "-f", "json"],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            return [{
                "title": f"opencli web read: {query}",
                "url": search_url,
                "date": "",
                "source": "opencli-web-read",
                "summary": r.stdout[:500],
            }]
    except Exception:
        pass
    return []


# ============================================================================
# 源 3: cninfo (巨潮资讯网静态 API)
# ============================================================================

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
CNINFO_QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"


def _ms_to_date(ms) -> str:
    """把 cninfo 的毫秒时间戳转为 YYYY-MM-DD；空值/非数字时返回原字符串或空串。"""
    if ms in (None, ""):
        return ""
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")
    except (ValueError, TypeError, OSError):
        return str(ms)


def _get_cninfo_org_id(stock: str) -> tuple[str, str]:
    """构造 cninfo 的 orgId 和 column（比搜索更可靠）。返回 (orgId, column)。"""
    if not stock:
        return "", "sse"
    if stock.startswith("6"):
        return f"gssh0{stock}", "sse"
    elif stock.startswith(("0", "3")):
        return f"gssz0{stock}", "szse"
    elif stock.startswith(("8", "4")):
        return f"gssz0{stock}", "bse"
    return "", "sse"


def search_cninfo(stock: str = "", query: str = "", category: str = "", limit: int = 10) -> list[dict]:
    """用 cninfo JSON API 搜索公告。需带 Referer/UA，需先获取 orgId。"""
    # 先获取 orgId
    org_id, column = _get_cninfo_org_id(stock) if stock else ("", "szse")
    stock_param = f"{stock},{org_id}" if stock and org_id else stock

    headers = {
        "User-Agent": UA,
        "Referer": "https://www.cninfo.com.cn/",
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    # category 映射
    cat_map = {
        "annual_report": "category_ndbg_szsh;",
        "interim_report": "category_bndbg_szsh;",
        "quarterly_report": "category_jdbg_szsh;",
        "performance_forecast": "category_yjyg_szsh;",
        "board_resolution": "category_dsjy_szsh;",
        "shareholders_meeting": "category_gddh_szsh;",
        "dividend": "category_fhpsz_szsh;",
        "major_asset_restructuring": "category_zczb_szsh;",
    }
    cat_param = cat_map.get(category, "")

    body = {
        "pageNum": 1,
        "pageSize": limit,
        "column": column,
        "tabName": "fulltext",
        "stock": stock_param,
        "searchkey": query,
        "category": cat_param,
        "plate": "",
        "seDate": "",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }

    try:
        r = requests.post(CNINFO_QUERY_URL, data=body, headers=headers, timeout=20)
        r.raise_for_status()
        data = r.json()
        announcements = data.get("announcements", []) or []
        results = []
        for ann in announcements[:limit]:
            adjunct_url = ann.get("adjunctUrl", "")
            pdf_url = f"https://static.cninfo.com.cn/{adjunct_url}" if adjunct_url else ""
            detail_url = f"https://www.cninfo.com.cn/new/disclosure/detail?stockCode={ann.get('secCode','')}&announcementId={ann.get('announcementId','')}"
            results.append({
                "title": ann.get("announcementTitle", "").replace("<em>", "").replace("</em>", ""),
                "url": detail_url,
                "pdf_url": pdf_url,
                "date": _ms_to_date(ann.get("announcementTime", "")),
                "source": "cninfo",
                "stock_code": ann.get("secCode", ""),
                "sec_name": ann.get("secName", ""),
                "summary": "",
            })
        print(f"[search][cninfo] 找到 {len(results)} 条结果", file=sys.stderr)
        return results
    except Exception as e:
        print(f"[search][cninfo] ✗ 查询失败: {e}", file=sys.stderr)
        return []


# ============================================================================
# 降级链
# ============================================================================

def search_fallback(query: str, stock: str = "", category: str = "", limit: int = 10) -> list[dict]:
    """按免 Key 优先降级：cninfo -> opencli -> mxsearch（仅有 Key 时）。"""
    # 1. cninfo：公开静态接口，无需 Key
    print("[search] 尝试免 Key 源 1/2: cninfo...", file=sys.stderr)
    results = search_cninfo(stock, query, category, limit)
    if results:
        return results
    time.sleep(1)

    # 2. opencli：本地工具，无需 Key
    print("[search] 尝试免 Key 源 2/2: opencli...", file=sys.stderr)
    results = search_opencli(query, limit)
    if results:
        return results

    # 3. mxsearch：只在用户已配置 Key 时作为可选增强
    if os.environ.get("MX_APIKEY"):
        time.sleep(1)
        print("[search] 尝试可选增强源: mxsearch...", file=sys.stderr)
        results = search_mxsearch(query, limit)
        if results:
            return results
    else:
        print("[search] 未配置 MX_APIKEY，已跳过可选 mxsearch；免 Key 搜索不受影响", file=sys.stderr)

    print("[search] ✗ 所有可用源均未找到结果", file=sys.stderr)
    return []


# ============================================================================
# 主入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="公告搜索（免 Key 优先：cninfo/opencli，mxsearch 为可选增强）")
    parser.add_argument("--source", choices=["mxsearch", "opencli", "cninfo", "auto"], default="auto", help="数据源（auto=降级链）")
    parser.add_argument("--query", default="", help="搜索关键词")
    parser.add_argument("--stock", default="", help="证券代码（cninfo 源用）")
    parser.add_argument("--category", default="", help="公告类型（cninfo 源用，如 annual_report）")
    parser.add_argument("--limit", type=int, default=10, help="结果数量上限")
    args = parser.parse_args()

    if not args.query and not args.stock:
        print("[search] ✗ 需要至少 --query 或 --stock", file=sys.stderr)
        return 1

    if args.source == "mxsearch":
        results = search_mxsearch(args.query, args.limit)
    elif args.source == "opencli":
        results = search_opencli(args.query, args.limit)
    elif args.source == "cninfo":
        results = search_cninfo(args.stock, args.query, args.category, args.limit)
    else:  # auto
        results = search_fallback(args.query, args.stock, args.category, args.limit)

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
