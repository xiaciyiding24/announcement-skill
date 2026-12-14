#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合同范本 / 示范文本检索脚本。

数据源（v1.3.0 起按实测结论收敛）：
  1. 本地合同模板库（templates/，离线可用，恒参与检索）
  2. 中国政府网政策文件库 JSON 接口（唯一实测可用的联网源）

  source=association / court 实测无可用公开接口，会回退到政策文件库并在 stderr
  说明回退原因；source=local 只查本地模板。详见下方"联网源"注释。

用法:
  python search_contract.py --query "采购合同"
  python search_contract.py --source local --query "劳动合同"
  python search_contract.py --source market --query "IT服务合同"
  python search_contract.py --type procurement  # 按合同类型搜索

输出: JSON 数组到 stdout，每条含 {title, url, date, source, summary, type}
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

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

# 合同类型映射
CONTRACT_TYPE_MAP = {
    "procurement": ["采购", "购买", "买卖", "购销"],
    "sales": ["销售", "出售", "供货"],
    "service": ["服务", "咨询", "技术", "外包"],
    "labor": ["劳动", "雇佣", "员工", "劳务"],
    "loan": ["借款", "贷款", "融资", "借贷"],
    "guarantee": ["担保", "保证"],
    "lease": ["租赁", "出租", "承租"],
    "partnership": ["合伙", "合作", "联营"],
    "construction": ["工程", "建设", "施工"],
    "ip": ["知识产权", "专利", "商标", "版权"],
}


def get_search_keywords(query: str, contract_type: str | None = None) -> list[str]:
    """获取搜索关键词列表。"""
    keywords = [query]

    # 如果指定了合同类型，添加相关关键词
    if contract_type and contract_type in CONTRACT_TYPE_MAP:
        keywords.extend(CONTRACT_TYPE_MAP[contract_type])

    # 添加"合同"关键词
    if "合同" not in query and "协议" not in query:
        keywords.append(query + "合同")

    return keywords


# ============================================================================
# 联网源：中国政府网政策文件库（实测可用）
# ============================================================================
#
# v1.3.0 重整说明（均为实测结论）：
#   * sousuo.www.gov.cn/search-gov/data 返回 JSON，字段稳定，是本模块唯一的
#     联网事实源；t=zhengcelibrary_gw（国务院文件）与 t=zhengcelibrary_bm
#     （部门文件）两个 tab 可用，t=zhcw / t=govall 对本查询返回 code=1001。
#   * so.samr.gov.cn / htsg.samr.gov.cn：DNS 不解析（getaddrinfo failed）。
#   * wenshu.court.gov.cn：正文由 JS 会话渲染，直连拿不到列表。
#   * pkulaw.com/search：返回 500。isc.org.cn/search：404。各协会站点无公开搜索接口。
#   旧实现对上述站点抓 HTML 的 <a> 标签猜标题，并把 date 写成 datetime.now()，
#   三个源实际恒返回 0 条或返回与查询无关的链接。现改为：能用的源只有一个，
#   association / court 回退到政策文件库并在 stderr 说明，不再伪造日期与出处。

GOV_SEARCH_URL = "https://sousuo.www.gov.cn/search-gov/data"
GOV_SITE_URL = "https://www.gov.cn/"
GOV_TABS = (
    {"tab": "zhengcelibrary_gw", "name": "中国政府网·国务院政策文件库"},
    {"tab": "zhengcelibrary_bm", "name": "中国政府网·部门政策文件库"},
)
REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://sousuo.www.gov.cn/",
    "Accept": "application/json, text/plain, */*",
}
_TAG_RE = re.compile(r"<[^>]+>")
# 查询里这类后缀不具区分度，用它做相关度过滤时先剥掉
_GENERIC_TAIL_RE = re.compile(
    r"(?:示范文本|范本|模板|参考|合同|协议|文本|通知|公告|办法|规定|意见|指引|指南|案例|纠纷|诉讼)+$")
_FALLBACK_HINTS = {
    "association": "行业协会范本站点无公开搜索接口（实测 isc.org.cn/search 返回 404），"
                   "已回退到中国政府网政策文件库",
    "court": "裁判文书网列表由 JS 会话渲染、pkulaw.com/search 返回 500（实测均不可用），"
             "已回退到中国政府网政策文件库",
}


def clean_markup(value) -> str:
    """去掉接口回传的 <em> 高亮标记与 HTML 实体，压缩空白。"""
    if not value:
        return ""
    text = _TAG_RE.sub("", str(value))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_date(item) -> str:
    """取接口给的真实发布日期（YYYY-MM-DD）；没有就返回空串，绝不臆造。"""
    raw = str(item.get("pubtimeStr") or "").strip()
    m = re.match(r"(\d{4})[.\-/年](\d{1,2})[.\-/月](\d{1,2})", raw)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return raw


def absolute_url(value, base: str = GOV_SITE_URL) -> str:
    """相对路径补全站名；接口给的绝对地址原样保留（避免出现 //）。"""
    u = str(value or "").strip()
    if not u:
        return ""
    if u.startswith(("http://", "https://")):
        return u
    return urljoin(base, u if u.startswith("/") else "/" + u)


def head_term(query: str) -> str:
    """查询里真正有区分度的部分，用于过滤政策库里"顺带提到"的无关文件。"""
    q = re.sub(r"\s+", "", query or "")
    stripped = _GENERIC_TAIL_RE.sub("", q)
    if stripped:
        return stripped
    return q[:2] if q else ""


def search_gov_library(query: str, limit: int = 10, tabs=GOV_TABS,
                       timeout: int = 15, require_relevant: bool = True) -> list[dict]:
    """在中国政府网政策文件库检索，返回按相关度排序的结果。

    每个 tab 各取一批，跨 tab 按 URL 去重；相关度=区分词是否命中标题/摘要。
    """
    query = (query or "").strip()
    if not query:
        return []
    term = head_term(query)
    fetched: dict[str, dict] = {}
    order: list[str] = []
    page_size = max(5, min(int(limit) * 3, 50))

    for tab in tabs:
        params = {"t": tab["tab"], "q": query, "p": 1, "n": page_size}
        try:
            resp = requests.get(GOV_SEARCH_URL, params=params,
                                headers=REQUEST_HEADERS, timeout=timeout)
        except Exception as e:  # noqa: BLE001 - 网络异常一律降级，不影响本地源
            print(f"[search][gov] {tab['name']} 请求失败: {type(e).__name__}: {e}",
                  file=sys.stderr)
            continue
        if getattr(resp, "status_code", 0) != 200:
            print(f"[search][gov] {tab['name']} HTTP {resp.status_code}，已跳过",
                  file=sys.stderr)
            continue
        try:
            payload = resp.json()
        except ValueError:
            print(f"[search][gov] {tab['name']} 返回非 JSON，已跳过", file=sys.stderr)
            continue
        if not isinstance(payload, dict):
            continue
        # code=1001 是"没有找到相关结果"，属正常空命中，不是错误
        items = ((payload.get("searchVO") or {}).get("listVO")) or []
        if not items:
            print(f"[search][gov] {tab['name']} 无命中（code={payload.get('code')}）",
                  file=sys.stderr)
        for it in items:
            if not isinstance(it, dict):
                continue
            title = clean_markup(it.get("title"))
            url = absolute_url(it.get("url"))
            if not title or not url or url in fetched:
                continue
            summary = clean_markup(it.get("summary"))
            haystack = f"{title} {summary}"
            score = 2 if term and term in title else (1 if term and term in summary else 0)
            if require_relevant and score == 0:
                continue
            fetched[url] = {
                "title": title,
                "url": url,
                "date": normalize_date(it),
                "source": tab["name"],
                "summary": summary[:200] or f"{tab['name']}检索结果",
                "type": "government",
                "doc_no": clean_markup(it.get("pcode")),
                "issuer": clean_markup(it.get("puborg"))[:60],
                "relevance": score,
            }
            order.append(url)

    ranked = list(fetched.values())
    ranked.sort(key=lambda r: order.index(r["url"]))            # 接口原序兜底
    ranked.sort(key=lambda r: r["date"] or "", reverse=True)    # 新→旧
    ranked.sort(key=lambda r: r["relevance"], reverse=True)     # 相关度优先（稳定排序）
    return ranked[:max(1, int(limit))]


def search_market(query: str, limit: int = 10) -> list[dict]:
    """政府合同示范文本相关政策文件（原 samr 搜索域名 DNS 不解析，见模块说明）。"""
    return search_gov_library(query, limit)


def search_association(query: str, limit: int = 10) -> list[dict]:
    """行业主管部门发布的合同范本文件（回退到政策文件库的部门文件 tab）。"""
    print(f"[search][association] {_FALLBACK_HINTS['association']}", file=sys.stderr)
    return search_gov_library(query, limit, tabs=GOV_TABS[1:])


def search_court(query: str, limit: int = 10) -> list[dict]:
    """合同相关的规范性文件（回退到政策文件库，不再冒充裁判文书）。"""
    print(f"[search][court] {_FALLBACK_HINTS['court']}", file=sys.stderr)
    return search_gov_library(query, limit)


# ============================================================================
# 本地合同模板搜索
# ============================================================================

def search_local_templates(query: str, contract_type: str | None = None, limit: int = 10) -> list[dict]:
    """搜索本地合同模板。"""
    templates_dir = Path(__file__).resolve().parent.parent / "templates"
    results = []

    if not templates_dir.exists():
        return results

    for template_file in sorted(templates_dir.glob("contracts-*.json")):
        if template_file.name.startswith("_"):
            continue

        try:
            content = template_file.read_text(encoding="utf-8")
            template = json.loads(content)

            # 检查是否匹配查询
            name_cn = template.get("name_cn", "")
            description = template.get("description", "")
            template_type = template.get("contract_type", "")

            # 简单关键词匹配
            match_score = 0
            for keyword in query.split():
                if keyword in name_cn:
                    match_score += 3
                if keyword in description:
                    match_score += 2
                if keyword in template_type:
                    match_score += 1

            # 类型匹配
            if contract_type and contract_type == template_type:
                match_score += 5

            # v1.1.5 修复：空查询（无结果时列出全部可用模板的备选分支）
            # 原因 match_score 恒为 0 返回空列表，现无查询词时列出全部模板。
            if match_score > 0 or (not query and not contract_type):
                results.append({
                    "title": name_cn,
                    "url": str(template_file),
                    "date": template.get("metadata", {}).get("created_at", ""),
                    "source": "本地模板库",
                    "summary": description,
                    "type": "local",
                    "template_id": template.get("template_id", ""),
                    "match_score": match_score,
                })
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue

    # 按匹配度排序
    results.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    return results[:limit]


# ============================================================================
# 统一搜索接口
# ============================================================================

def search_contracts(
    query: str,
    source: str = "auto",
    contract_type: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """统一合同搜索接口：本地模板恒参与，联网源按 source 选择。

    auto 只打一次政策文件库即覆盖 market/association/court 三个名义源
    （它们实测都是同一个接口），避免同一查询重复请求三遍。
    """
    results = []

    # 首先搜索本地模板
    local_results = search_local_templates(query, contract_type, limit)
    results.extend(local_results)

    # 根据指定源搜索
    if source == "auto":
        results.extend(search_market(query, limit))
        print("[search] market/association/court 三个源实测收敛为同一政策文件库，"
              "auto 模式已合并为一次检索", file=sys.stderr)
    elif source == "market":
        results.extend(search_market(query, limit))
    elif source == "association":
        results.extend(search_association(query, limit))
    elif source == "court":
        results.extend(search_court(query, limit))
    elif source != "local":
        raise ValueError(f"未知数据源: {source}（可选 auto/market/association/court/local）")

    # 去重：标题或 URL 任一命中即视为同一条
    seen: set[tuple[str, str]] = set()
    unique_results = []
    for r in results:
        key = (r.get("title", ""), r.get("url", ""))
        if key not in seen:
            seen.add(key)
            unique_results.append(r)

    return unique_results[:limit]


# ============================================================================
# CLI
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="合同范本搜索脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python search_contract.py --query "采购合同"                  # 本地模板 + 政策文件库
  python search_contract.py --source local --query "劳动合同"    # 只查本地模板（离线）
  python search_contract.py --source market --query "IT服务合同"
  python search_contract.py --source association --query "IT服务合同"  # 部门文件 tab
  python search_contract.py --type procurement  # 按合同类型搜索

注：association / court 两个源实测无公开接口，会回退到中国政府网政策文件库，
    并在 stderr 打印回退原因；结果里的 source 字段反映真实出处，不冒充协会或法院。
        """
    )

    parser.add_argument("--query", "-q", default="", help="搜索关键词")
    parser.add_argument("--source", "-s", choices=["auto", "market", "association", "court", "local"],
                        default="auto",
                        help="数据源（auto=本地模板+政策文件库各一次；"
                             "association/court 实测回退到政策文件库）")
    parser.add_argument("--type", "-t", help="合同类型（procurement/sales/service/labor/loan等）")
    parser.add_argument("--limit", "-l", type=int, default=10, help="返回结果数量限制")
    parser.add_argument("--output", "-o", help="输出JSON文件路径")

    args = parser.parse_args()

    # 如果没有查询词但有类型，使用类型作为查询
    query = args.query
    if not query and args.type:
        query = CONTRACT_TYPE_MAP.get(args.type, [args.type])[0]

    if not query:
        parser.print_help()
        sys.exit(1)

    print(f"[search] 搜索合同范本：{query}", file=sys.stderr)
    if args.type:
        print(f"[search] 合同类型：{args.type}", file=sys.stderr)

    results = search_contracts(
        query=query,
        source=args.source,
        contract_type=args.type,
        limit=args.limit,
    )

    if not results:
        print("[search] 未找到匹配的合同范本", file=sys.stderr)
        # 提供本地模板列表作为备选
        print("\n可用的本地合同模板：", file=sys.stderr)
        local_templates = search_local_templates("", limit=20)
        for t in local_templates:
            print(f"  - {t['title']} ({t.get('template_id', '')})", file=sys.stderr)
    else:
        print(f"[search] 找到 {len(results)} 个结果", file=sys.stderr)

    # 输出结果
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[search] 结果已保存：{output_path}", file=sys.stderr)
    else:
        print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
