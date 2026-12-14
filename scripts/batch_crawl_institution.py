#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 批量机构公告爬取脚本。

功能：指定机构 -> 双源爬取全部公告（cninfo + 官网）-> 自动分类 -> 生成模板 -> 分类存储。

子命令:
  discover          发现公告列表（用户提供证券代码/URL/名称）
  crawl             批量下载公告
  classify          对已爬取公告自动分类
  generate-templates  从分类后公告生成模板
  full              一站式：discover -> crawl -> classify -> generate-templates

用法:
  # 按证券代码全流程（推荐，cninfo 最可靠）
  python batch_crawl_institution.py full --stock 600519 --max 100 --classify-by type

  # 按官网 URL 全流程
  python batch_crawl_institution.py full --url <公告列表URL> --institution "<机构名>" --max 50

  # 仅发现公告列表
  python batch_crawl_institution.py discover --stock 600519

  # 仅对已爬取的公告重新分类
  python batch_crawl_institution.py classify --institution 600519 --classify-by type

  # 仅生成模板（从已分类的公告）
  python batch_crawl_institution.py generate-templates --institution 600519
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, quote

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout,):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("[batch] ✗ 依赖缺失: pip install requests beautifulsoup4 lxml", file=sys.stderr)
    sys.exit(1)

from _paths import SKILL_DIR, resolve_inside
CRAWLED_DIR = SKILL_DIR / "library" / "crawled"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}

# cninfo API
CNINFO_QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_PDF_BASE = "https://static.cninfo.com.cn/"

# ============================================================================
# 分类规则引擎
# ============================================================================

CLASSIFICATION_RULES: dict[str, list[str]] = {
    "annual-report": ["年度报告", "年报", "annual report"],
    "interim-report": ["半年度报告", "半年报", "interim report"],
    "quarterly-report": ["季度报告", "季报", "一季报", "三季报", "quarterly"],
    "performance-forecast": ["业绩预告"],
    "performance-express": ["业绩快报"],
    "board-resolution": ["董事会决议", "董事会公告", "董事会审议"],
    "supervisor-resolution": ["监事会决议"],
    "shareholders-meeting": ["股东大会", "股东会"],
    "dividend": ["分红", "派息", "送股", "转增", "利润分配", "权益分派"],
    "major-asset-restructuring": ["重大资产重组", "重组报告", "并购"],
    "related-party-transaction": ["关联交易"],
    "external-guarantee": ["担保"],
    "external-investment": ["对外投资", "设立子公司", "增资"],
    "shareholding-change": ["增持", "减持", "权益变动"],
    "equity-incentive": ["股权激励", "限制性股票", "股票期权"],
    "executive-change": ["高管", "辞职", "聘任", "离任", "人事变动", "人事任免"],
    "prospectus": ["招股", "募集说明书"],
    "correction": ["更正", "补充公告", "取消"],
    "convertible-bond": ["可转债", "可转换公司债"],
    "corporate-bond": ["公司债", "债券发行", "债券兑付", "付息"],
    "rating": ["评级", "信用等级"],
    "trustee-report": ["受托管理", "督导"],
    "liquidation": ["清算", "清盘", "终止上市"],
    "tender-notice": ["招标公告", "采购公告"],
    "bidding-result": ["中标", "成交公告"],
    "auction": ["拍卖"],
    "bankruptcy": ["破产", "重整"],
    "procurement": ["采购", "招标"],
    "recruitment": ["招聘", "招录"],
    "admission": ["招生", "录取"],
    "esg-report": ["社会责任", "ESG", "可持续发展"],
    "other": [],
}


def classify_announcement(title: str, content: str = "") -> str:
    """根据标题和内容自动分类公告。返回分类 key。"""
    text = (title + " " + content[:500]).lower()
    for category, keywords in CLASSIFICATION_RULES.items():
        if category == "other":
            continue
        for kw in keywords:
            if kw.lower() in text:
                return category
    return "other"


def get_category_name(category: str) -> str:
    """分类 key -> 中文名。"""
    names = {
        "annual-report": "年度报告", "interim-report": "半年度报告", "quarterly-report": "季度报告",
        "performance-forecast": "业绩预告", "performance-express": "业绩快报",
        "board-resolution": "董事会决议", "supervisor-resolution": "监事会决议",
        "shareholders-meeting": "股东大会", "dividend": "分红派息",
        "major-asset-restructuring": "重大资产重组", "related-party-transaction": "关联交易",
        "external-guarantee": "对外担保", "external-investment": "对外投资",
        "shareholding-change": "增减持", "equity-incentive": "股权激励",
        "executive-change": "高管变动", "prospectus": "招股说明书",
        "correction": "更正/补充", "convertible-bond": "可转债",
        "corporate-bond": "公司债券", "rating": "评级公告",
        "trustee-report": "受托管理", "liquidation": "清算/终止",
        "tender-notice": "招标公告", "bidding-result": "中标公告",
        "auction": "拍卖公告", "bankruptcy": "破产重整",
        "procurement": "采购公告", "recruitment": "招聘公告",
        "admission": "招生公告", "esg-report": "ESG/社会责任",
        "other": "其他",
    }
    return names.get(category, category)


# ============================================================================
# 工具函数
# ============================================================================

def ensure_dirs(institution: str) -> Path:
    # institution 来自命令行/抓取结果，未过滤时 `../../x` 会把抓取数据写到技能包外
    d = resolve_inside(CRAWLED_DIR, institution, fallback="other")
    d.mkdir(parents=True, exist_ok=True)
    return d


def url_hash(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件再原子替换：中途断电/异常不会留下半截 JSON 毁掉索引
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path, default=None):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"[crawl] ⚠ {path.name} 已损坏（{e}），使用空数据重建，原文件备份为 .bad",
                  file=sys.stderr)
            try:
                path.replace(path.with_suffix(path.suffix + ".bad"))
            except OSError:
                pass
    return default if default is not None else {}


# ============================================================================
# 阶段 1: 发现公告列表
# ============================================================================

def _get_cninfo_org_id(stock: str) -> tuple[str, str]:
    """构造 cninfo 的 orgId 和 column（比搜索更可靠）。返回 (orgId, column)。"""
    if not stock:
        return "", "sse"
    if stock.startswith("6"):
        # 沪市: gssh0 + 代码
        return f"gssh0{stock}", "sse"
    elif stock.startswith(("0", "3")):
        # 深市: gssz0 + 代码
        return f"gssz0{stock}", "szse"
    elif stock.startswith(("8", "4")):
        # 北交所
        return f"gssz0{stock}", "bse"
    return "", "sse"


def _ms_to_date(ms) -> str:
    """把 cninfo 的毫秒时间戳转为 YYYY-MM-DD；空值/非数字时返回原字符串或空串。"""
    if ms in (None, ""):
        return ""
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")
    except (ValueError, TypeError, OSError):
        return str(ms)


def discover_cninfo(stock: str, max_count: int = 100) -> list[dict]:
    """通过 cninfo API 发现公告列表。返回 [{title, url, pdf_url, date, source}]。"""
    # 先获取 orgId
    org_id, column = _get_cninfo_org_id(stock)
    if not org_id:
        print(f"[batch][discover][cninfo] ✗ 无法获取 orgId（stock={stock}），尝试用 searchkey", file=sys.stderr)
        stock_param = ""
        searchkey = stock
    else:
        stock_param = f"{stock},{org_id}"
        searchkey = ""

    results = []
    page_size = min(max_count, 30)  # cninfo API 单页上限 30
    page_num = 1

    while len(results) < max_count:
        body = {
            "pageNum": page_num, "pageSize": page_size,
            "column": column, "tabName": "fulltext",
            "stock": stock_param, "searchkey": searchkey,
            "category": "", "plate": "", "seDate": "",
            "sortName": "", "sortType": "", "isHLtitle": "true",
        }
        headers = {**HEADERS, "Referer": "https://www.cninfo.com.cn/", "X-Requested-With": "XMLHttpRequest"}

        try:
            r = requests.post(CNINFO_QUERY_URL, data=body, headers=headers, timeout=20)
            r.raise_for_status()
            data = r.json()
            announcements = data.get("announcements", []) or []
            if not announcements:
                break

            for ann in announcements:
                if len(results) >= max_count:
                    break
                # searchkey 模式：只有传入的是 6 位代码时 secCode 才可比；
                # 传公司名时按 secCode 过滤等于要求"代码==名称"，结果恒为空。
                if searchkey and re.fullmatch(r"\d{6}", stock) \
                        and ann.get("secCode", "") != stock:
                    continue
                adjunct = ann.get("adjunctUrl", "")
                pdf_url = CNINFO_PDF_BASE + adjunct if adjunct else ""
                detail_url = f"https://www.cninfo.com.cn/new/disclosure/detail?stockCode={ann.get('secCode','')}&announcementId={ann.get('announcementId','')}"
                results.append({
                    "title": ann.get("announcementTitle", "").replace("<em>", "").replace("</em>", ""),
                    "url": detail_url,
                    "pdf_url": pdf_url,
                    "date": _ms_to_date(ann.get("announcementTime", "")),
                    "stock_code": ann.get("secCode", ""),
                    "sec_name": ann.get("secName", ""),
                    "source": "cninfo",
                })

            if len(announcements) < page_size:
                break
            page_num += 1
            time.sleep(1)  # 限频
        except Exception as e:
            print(f"[batch][discover][cninfo] 第 {page_num} 页失败: {e}", file=sys.stderr)
            break

    print(f"[batch][discover][cninfo] 发现 {len(results)} 条公告（stock={stock}, orgId={org_id}）")
    return results


def discover_website(url: str, max_count: int = 100) -> list[dict]:
    """从官网公告列表页爬取公告链接。"""
    results = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            print(f"[batch][discover][website] HTTP {r.status_code}", file=sys.stderr)
            return results
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding or "utf-8"

        soup = BeautifulSoup(r.text, "lxml")

        # 通用公告链接选择器
        link_selectors = [
            "a[href*='announcement']", "a[href*='notice']", "a[href*='disclosure']",
            "a[href*='gonggao']", "a[href*='公告']",
            ".notice-list a", ".announcement-list a", ".news-list a",
            ".list-content a", ".content-list a",
        ]

        seen_urls = set()
        for sel in link_selectors:
            for a in soup.select(sel):
                href = a.get("href", "")
                if not href or href.startswith("#") or href.startswith("javascript:"):
                    continue
                full_url = urljoin(url, href)
                if full_url in seen_urls:
                    continue
                seen_urls.add(full_url)
                title = a.get_text(strip=True)
                if len(title) < 5:
                    continue
                results.append({
                    "title": title,
                    "url": full_url,
                    "pdf_url": "",
                    "date": "",
                    "source": "website",
                })
                if len(results) >= max_count:
                    break
            if len(results) >= max_count:
                break

        # 如果没找到，尝试所有带文本的链接
        if not results:
            for a in soup.find_all("a", href=True):
                title = a.get_text(strip=True)
                if len(title) > 10 and any(kw in title for kw in ["公告", "通知", "报告", "决议", "声明"]):
                    full_url = urljoin(url, a["href"])
                    if full_url not in seen_urls:
                        seen_urls.add(full_url)
                        results.append({
                            "title": title, "url": full_url, "pdf_url": "",
                            "date": "", "source": "website",
                        })
                        if len(results) >= max_count:
                            break

    except Exception as e:
        print(f"[batch][discover][website] 失败: {e}", file=sys.stderr)

    print(f"[batch][discover][website] 发现 {len(results)} 条公告（url={url}）")
    return results


def cmd_discover(args) -> int:
    """发现公告列表。"""
    institution = args.institution or args.stock or "unknown"
    inst_dir = ensure_dirs(institution)

    all_results: list[dict] = []
    seen_hashes = set()

    # 源 1: cninfo
    if args.stock:
        cninfo_results = discover_cninfo(args.stock, args.max)
        for r in cninfo_results:
            h = url_hash(r["url"])
            if h not in seen_hashes:
                seen_hashes.add(h)
                all_results.append(r)

    # 源 2: 官网
    if args.url:
        website_results = discover_website(args.url, args.max)
        for r in website_results:
            h = url_hash(r["url"])
            if h not in seen_hashes:
                seen_hashes.add(h)
                all_results.append(r)

    if not all_results:
        print("[batch][discover] ✗ 未发现任何公告", file=sys.stderr)
        return 1

    # 保存发现结果
    meta = {
        "institution": institution,
        "stock": args.stock,
        "url": args.url,
        "discovered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_count": len(all_results),
        "sources": list(set(r["source"] for r in all_results)),
    }
    save_json(inst_dir / "_discovered.json", {"meta": meta, "items": all_results})
    print(f"[batch][discover] ✓ 共发现 {len(all_results)} 条公告（去重后）")
    print(f"  保存到: {inst_dir / '_discovered.json'}")

    # 预览分类
    print(f"\n  预览分类:")
    cat_count = Counter(classify_announcement(r["title"]) for r in all_results)
    for cat, cnt in cat_count.most_common():
        print(f"    {get_category_name(cat)}: {cnt} 条")
    return 0


# ============================================================================
# 阶段 2: 批量下载公告
# ============================================================================

def cmd_crawl(args) -> int:
    """批量下载已发现的公告。"""
    institution = args.institution or args.stock or "unknown"
    inst_dir = ensure_dirs(institution)
    discovered_path = inst_dir / "_discovered.json"

    if not discovered_path.exists():
        print(f"[batch][crawl] ✗ 未找到发现结果，请先运行 discover", file=sys.stderr)
        return 1

    data = load_json(discovered_path)
    items = data.get("items", [])
    max_count = args.max or len(items)

    print(f"[batch][crawl] 开始下载 {min(max_count, len(items))}/{len(items)} 条公告...")

    crawled: list[dict] = []
    for i, item in enumerate(items[:max_count]):
        title = item["title"]
        url = item["url"]
        pdf_url = item.get("pdf_url", "")
        date = item.get("date", "")

        # 跳过已下载的
        h = url_hash(url)
        local_pdf = inst_dir / "raw" / f"{h}.pdf"
        local_json = inst_dir / "raw" / f"{h}.json"
        if local_json.exists():
            print(f"  [{i+1}/{max_count}] 跳过（已下载）: {title[:40]}")
            crawled.append(load_json(local_json))
            continue

        print(f"  [{i+1}/{max_count}] 下载: {title[:50]}...")

        result = {
            "title": title, "url": url, "pdf_url": pdf_url, "date": date,
            "source": item.get("source", ""), "url_hash": h,
            "crawled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        # 下载 PDF
        if pdf_url:
            try:
                r = requests.get(pdf_url, headers=HEADERS, timeout=30)
                if r.status_code == 200:
                    local_pdf.parent.mkdir(parents=True, exist_ok=True)
                    local_pdf.write_bytes(r.content)
                    result["local_pdf"] = str(local_pdf)
                    result["file_size"] = len(r.content)
            except Exception as e:
                print(f"    PDF 下载失败: {e}", file=sys.stderr)

        # 如果没有 PDF，尝试爬取网页正文
        if not local_pdf.exists():
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 200:
                    if not r.encoding or r.encoding.lower() == "iso-8859-1":
                        r.encoding = r.apparent_encoding or "utf-8"
                    soup = BeautifulSoup(r.text, "lxml")
                    # 提取正文
                    for tag in soup.find_all(["script", "style", "nav", "footer"]):
                        tag.decompose()
                    body = soup.body or soup
                    text = body.get_text(separator="\n", strip=True)
                    result["content_text"] = text[:5000]
            except Exception as e:
                print(f"    网页爬取失败: {e}", file=sys.stderr)

        # 自动分类
        result["category"] = classify_announcement(title, result.get("content_text", ""))

        save_json(local_json, result)
        crawled.append(result)
        time.sleep(1)  # 限频

    # 更新元信息
    meta = load_json(inst_dir / "_meta.json", {})
    meta.update({
        "institution": institution,
        "crawled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "crawled_count": len(crawled),
        "categories": dict(Counter(r["category"] for r in crawled)),
    })
    save_json(inst_dir / "_meta.json", meta)

    print(f"\n[batch][crawl] ✓ 下载完成: {len(crawled)} 条")
    print(f"  分类统计:")
    for cat, cnt in Counter(r["category"] for r in crawled).most_common():
        print(f"    {get_category_name(cat)}: {cnt} 条")
    return 0


# ============================================================================
# 阶段 3: 分类整理
# ============================================================================

def cmd_classify(args) -> int:
    """对已爬取的公告进行分类整理。"""
    institution = args.institution or args.stock or "unknown"
    inst_dir = ensure_dirs(institution)
    raw_dir = inst_dir / "raw"

    if not raw_dir.exists():
        print(f"[batch][classify] ✗ 未找到爬取结果", file=sys.stderr)
        return 1

    # 加载所有已爬取的公告
    items = []
    for f in raw_dir.glob("*.json"):
        data = load_json(f)
        data["_file"] = f.name
        items.append(data)

    print(f"[batch][classify] 共 {len(items)} 条公告待分类")

    # 重新分类
    classify_by = args.classify_by
    classification: dict[str, list[dict]] = defaultdict(list)

    for item in items:
        if classify_by == "type":
            cat = item.get("category") or classify_announcement(item.get("title", ""))
        elif classify_by == "date":
            date = item.get("date", "")
            cat = date[:4] if date else "unknown"
        elif classify_by == "topic":
            # 按主题大类分
            cat = _get_topic(item.get("category") or classify_announcement(item.get("title", "")))
        else:
            cat = item.get("category", "other")

        item["classified_as"] = cat
        classification[cat].append(item)

    # 保存分类结果（待用户确认）
    result = {
        "institution": institution,
        "classify_by": classify_by,
        "classified_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(items),
        "categories": {},
    }
    for cat, items_in_cat in sorted(classification.items()):
        result["categories"][cat] = {
            "name": get_category_name(cat) if classify_by == "type" else cat,
            "count": len(items_in_cat),
            "items": [{"title": i.get("title", ""), "url": i.get("url", ""), "date": i.get("date", ""), "file": i.get("_file", "")} for i in items_in_cat],
        }

    save_json(inst_dir / "_classification.json", result)
    print(f"\n[batch][classify] ✓ 分类完成（按 {classify_by}）:")
    for cat, info in result["categories"].items():
        print(f"  {info['name']}: {info['count']} 条")
    print(f"\n  分类结果待确认: {inst_dir / '_classification.json'}")
    print(f"  用户确认后运行: python batch_crawl_institution.py generate-templates --institution {institution}")
    return 0


def _get_topic(category: str) -> str:
    """把细分类别归入主题大类。"""
    topic_map = {
        "财务类": ["annual-report", "interim-report", "quarterly-report", "performance-forecast", "performance-express", "esg-report"],
        "治理类": ["board-resolution", "supervisor-resolution", "shareholders-meeting", "executive-change", "equity-incentive", "correction"],
        "交易类": ["major-asset-restructuring", "related-party-transaction", "external-guarantee", "external-investment", "shareholding-change"],
        "融资类": ["prospectus", "convertible-bond", "corporate-bond", "dividend"],
        "评级类": ["rating", "trustee-report"],
        "其他": ["liquidation", "tender-notice", "bidding-result", "auction", "bankruptcy", "procurement", "recruitment", "admission", "other"],
    }
    for topic, cats in topic_map.items():
        if category in cats:
            return topic
    return "其他"


# ============================================================================
# 阶段 4: 生成模板
# ============================================================================

def cmd_generate_templates(args) -> int:
    """从已分类的公告生成模板。"""
    institution = args.institution or args.stock or "unknown"
    inst_dir = ensure_dirs(institution)
    classification_path = inst_dir / "_classification.json"

    if not classification_path.exists():
        print(f"[batch][generate] ✗ 未找到分类结果，请先运行 classify", file=sys.stderr)
        return 1

    classification = load_json(classification_path)
    raw_dir = inst_dir / "raw"
    templates_dir = inst_dir / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)

    print(f"[batch][generate] 开始为 {len(classification['categories'])} 个分类生成模板...")

    generated = 0
    for cat, info in classification["categories"].items():
        items = info.get("items", [])
        if not items:
            continue

        # 取该分类中内容最丰富的一份作为模板样本
        best_item = None
        best_len = 0
        for item_meta in items:
            json_file = raw_dir / item_meta.get("file", "")
            if json_file.exists():
                data = load_json(json_file)
                content_len = len(data.get("content_text", ""))
                if content_len > best_len:
                    best_len = content_len
                    best_item = data

        if not best_item:
            # 没有内容，用第一个
            if items:
                jf = raw_dir / items[0].get("file", "")
                if jf.exists():
                    best_item = load_json(jf)

        if not best_item:
            continue

        # 生成模板
        template = _build_template_from_item(best_item, cat, institution)
        template_path = templates_dir / f"{cat}.json"
        save_json(template_path, template)
        print(f"  ✓ {get_category_name(cat)}: 模板已生成（{len(template.get('fields', []))} 字段）")
        generated += 1

    # 更新元信息
    meta = load_json(inst_dir / "_meta.json", {})
    meta["templates_generated"] = generated
    meta["template_generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_json(inst_dir / "_meta.json", meta)

    print(f"\n[batch][generate] ✓ 共生成 {generated} 个模板")
    print(f"  模板目录: {templates_dir}")
    print(f"  这些模板可导入主模板库: python manage_library.py add --file <模板.json>")
    return 0


def _build_template_from_item(item: dict, category: str, institution: str) -> dict:
    """从公告项构建模板 JSON。"""
    title = item.get("title", "")
    content = item.get("content_text", "")

    # 从标题提取字段线索
    fields = []
    # 通用字段
    fields.append({"key": "title", "label": "公告标题", "type": "string", "required": True})
    fields.append({"key": "publish_date", "label": "公告日期", "type": "date", "required": True})
    fields.append({"key": "source_url", "label": "来源URL", "type": "string", "required": False})

    # 从内容提取可能的字段（简单启发式）
    # 查找"标签：值"模式的字段
    seen_labels = set()
    for i, m in enumerate(re.finditer(r'([一-龥]{2,8})[：:]\s*([^\n]{2,50})', content[:3000])):
        if i >= 15:
            break
        label = m.group(1)
        if label in seen_labels:
            continue
        seen_labels.add(label)
        key = re.sub(r'[^\w]', '', label).lower() or f"field_{i}"
        fields.append({"key": key, "label": label, "type": "string", "required": False})

    # 从内容提取章节
    sections = []
    for line in content.split("\n"):
        line = line.strip()
        if re.match(r'^[一二三四五六七八九十]+[、.\s]', line) or re.match(r'^第[一二三四五六七八九十]+[章节]', line):
            heading = re.sub(r'^[一二三四五六七八九十]+[、.\s]\s*', '', line)
            heading = re.sub(r'^第[一二三四五六七八九十]+[章节]\s*', '', heading)
            if heading and len(heading) < 50:
                sections.append({"heading": heading, "level": "H2", "body": ""})

    if not sections:
        sections = [{"heading": "正文", "level": "H2", "body": "${content}"}]
        fields.append({"key": "content", "label": "正文内容", "type": "text", "required": True})

    # 推断机构类型
    inst_type = _infer_institution_type(title, content)

    template = {
        "template_id": f"learned-{institution}-{category}",
        "institution_type": inst_type,
        "announcement_type": category,
        "name_cn": f"{get_category_name(category)}（从{institution}学习）",
        "name_en": category,
        "style_preset": _recommend_preset(inst_type),
        "fields": fields[:20],
        "structure": {
            "title": {"text": "${title}", "level": "H1"},
            "sections": sections[:10],
            "signature": {"text_template": "${publish_date}", "align": "right"},
        },
        "fonts": {"inherits": _recommend_preset(inst_type)},
        "metadata": {
            "source": "batch_crawled",
            "source_institution": institution,
            "source_title": title,
            "source_url": item.get("url", ""),
            "created_at": datetime.now().strftime("%Y-%m-%d"),
        },
    }
    return template


def _infer_institution_type(title: str, content: str) -> str:
    text = title + " " + content
    if "股份有限公司" in title or "上市" in text:
        return "listed-company"
    if "银行" in text: return "bank"
    if "基金" in text: return "fund-public"
    if "证券" in text or "券商" in text: return "securities"
    if "保险" in text: return "insurance"
    if "城投" in text: return "city-investment"
    if "政府" in text or "人民" in title: return "government"
    if "大学" in text or "学院" in text: return "university"
    if "法院" in text or "破产" in text: return "judicial"
    return "private"


def _recommend_preset(inst_type: str) -> str:
    if inst_type in ("government", "soe", "judicial", "institution"):
        return "government-redhead"
    if inst_type in ("private", "foreign", "internet", "university", "association", "professional"):
        return "commercial-clean"
    return "listed-disclosure"


# ============================================================================
# 阶段 5: 一站式全流程
# ============================================================================

def cmd_full(args) -> int:
    """一站式：discover -> crawl -> classify -> generate-templates。"""
    print("=" * 60)
    print(f"  批量机构公告爬取 - 全流程")
    print(f"  机构: {args.institution or args.stock or 'unknown'}")
    print(f"  数量上限: {args.max}")
    print(f"  分类方式: {args.classify_by}")
    print("=" * 60)

    # 1. 发现
    print("\n>>> 阶段 1/4: 发现公告列表")
    ret = cmd_discover(args)
    if ret != 0:
        print("[batch][full] ✗ 发现阶段失败", file=sys.stderr)
        return ret

    # 2. 爬取
    print("\n>>> 阶段 2/4: 批量下载公告")
    ret = cmd_crawl(args)
    if ret != 0:
        print("[batch][full] ⚠ 爬取阶段有错误，继续分类", file=sys.stderr)

    # 3. 分类
    print("\n>>> 阶段 3/4: 自动分类")
    ret = cmd_classify(args)
    if ret != 0:
        print("[batch][full] ✗ 分类阶段失败", file=sys.stderr)
        return ret

    # 4. 生成模板
    print("\n>>> 阶段 4/4: 生成模板")
    ret = cmd_generate_templates(args)

    # 汇总
    institution = args.institution or args.stock or "unknown"
    inst_dir = CRAWLED_DIR / institution
    meta = load_json(inst_dir / "_meta.json", {})
    print("\n" + "=" * 60)
    print(f"  全流程完成！")
    print(f"  机构: {institution}")
    print(f"  爬取数量: {meta.get('crawled_count', 0)}")
    print(f"  生成模板: {meta.get('templates_generated', 0)}")
    print(f"  存储目录: {inst_dir}")
    print(f"  分类结果: {inst_dir / '_classification.json'}（待用户确认）")
    print(f"  模板目录: {inst_dir / 'templates'}")
    print("=" * 60)
    return ret


# ============================================================================
# 主入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="批量机构公告爬取（双源+自动分类+模板生成）")
    sub = parser.add_subparsers(dest="command")

    common_args = [
        ("--stock", {"default": "", "help": "证券代码（cninfo 源）"}),
        ("--url", {"default": "", "help": "官网公告列表页 URL"}),
        ("--institution", {"default": "", "help": "机构名称（用于目录命名）"}),
        ("--max", {"type": int, "default": 100, "help": "最大爬取数量"}),
        ("--classify-by", {"choices": ["type", "date", "topic"], "default": "type", "help": "分类方式"}),
    ]

    for cmd_name in ["discover", "crawl", "classify", "generate-templates", "full"]:
        p = sub.add_parser(cmd_name)
        for arg_name, arg_opts in common_args:
            p.add_argument(arg_name, **arg_opts)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1

    handlers = {
        "discover": cmd_discover,
        "crawl": cmd_crawl,
        "classify": cmd_classify,
        "generate-templates": cmd_generate_templates,
        "full": cmd_full,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
