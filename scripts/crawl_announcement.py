#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 静态公告爬虫。

用 requests + BeautifulSoup 抓取公告页面，提取标题/正文/日期/表格。
遵守 robots.txt，限频 1 rps，带真实 UA。

用法:
  python crawl_announcement.py --url <url> --output <result.json>
  python crawl_announcement.py --url <url> --output <result.json> --download-pdf <pdf_path>

适合 cninfo 详情页、官网公告页。强反爬站点（CSRC/银行）请用 control-browser 或 kimi-webbridge。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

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
    print("[crawl] ✗ 依赖缺失，请运行: pip install requests beautifulsoup4 lxml", file=sys.stderr)
    sys.exit(1)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}

# 正文选择器（按优先级）
ARTICLE_SELECTORS = [
    "article", "main", ".detail-content", ".article-content", ".content",
    ".announcement-detail", ".notice-content", ".disclosure-detail",
    "#content", ".main-content", ".news-content", ".text-content",
    ".detail", ".body-content", ".article-body",
]

# 标题选择器
TITLE_SELECTORS = [
    "h1", ".article-title", ".notice-title", ".detail-title",
    ".announcement-title", ".news-title", "title",
]

# 日期正则
DATE_PATTERNS = [
    r"(20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
    r"(20\d{2}-\d{2}-\d{2})",
]


def _ua_token() -> str:
    """从请求 UA 里取一个可比较的产品 token（如 MyCrawler/1.0 -> mycrawler）。"""
    ua = HEADERS.get("User-Agent", "")
    return ua.split("/")[0].strip().lower().replace(" ", "")


def _robots_rules_for(text: str, ua: str) -> list[tuple[str, str]]:
    """按 User-agent 分组解析 robots.txt，返回适用于本爬虫的 (allow|disallow, path) 规则。

    旧实现把所有 Disallow 行混在一起判断，站点为别的爬虫（如 baiduspider）写的
    Disallow 会把本工具一起拦掉。
    """
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(val.lower())
        elif key in ("allow", "disallow"):
            if not agents:
                agents = ["*"]
            if val:
                rules.append((key, val))
    if agents and rules:
        groups.append((agents, rules))

    applicable: list[tuple[str, str]] = []
    for g_agents, g_rules in groups:
        for a in g_agents:
            if a == "*" or (ua and ua in a):
                applicable.extend(g_rules)
                break
    return applicable


def _path_allowed(path: str, rules: list[tuple[str, str]]) -> bool:
    """最长前缀匹配：命中更长的 Allow 视为放行（robots 惯例）。"""
    best_len, verdict = -1, True
    for kind, prefix in rules:
        if path.startswith(prefix) and len(prefix) > best_len:
            best_len, verdict = len(prefix), kind == "allow"
    return verdict


def check_robots(url: str) -> bool:
    """检查 robots.txt 是否允许本爬虫抓取该路径。"""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        r = requests.get(robots_url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return True  # 无 robots.txt 视为允许
        rules = _robots_rules_for(r.text, _ua_token())
        if not rules:
            return True
        if not _path_allowed(parsed.path, rules):
            print(f"[crawl] ✗ robots.txt 禁止本爬虫抓取: {parsed.path}", file=sys.stderr)
            return False
        return True
    except Exception:
        return True  # robots.txt 获取失败视为允许


def fetch_url(url: str, timeout: int = 20) -> requests.Response | None:
    """带重试的 URL 抓取。"""
    for attempt in range(2):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
            if r.status_code == 200:
                # 修中文编码
                if not r.encoding or r.encoding.lower() == "iso-8859-1":
                    r.encoding = r.apparent_encoding or "utf-8"
                # GBK 系列用 gb18030
                if r.encoding and r.encoding.lower() in ("gbk", "gb2312"):
                    r.encoding = "gb18030"
                return r
            elif r.status_code in (403, 429):
                print(f"[crawl] ✗ HTTP {r.status_code}（反爬/限流），建议用 control-browser 或 kimi-webbridge", file=sys.stderr)
                return None
            else:
                print(f"[crawl] ✗ HTTP {r.status_code}", file=sys.stderr)
                if attempt == 0:
                    time.sleep(2)
                    continue
                return None
        except requests.Timeout:
            print(f"[crawl] ✗ 超时（{timeout}s）", file=sys.stderr)
            return None
        except Exception as e:
            print(f"[crawl] ✗ 异常: {e}", file=sys.stderr)
            if attempt == 0:
                time.sleep(2)
                continue
            return None
    return None


def extract_title(soup: BeautifulSoup) -> str:
    """提取标题。"""
    for sel in TITLE_SELECTORS:
        el = soup.select_one(sel)
        if el:
            text = el.get_text(strip=True)
            if text and len(text) > 2:
                return text
    return ""


def extract_date(soup: BeautifulSoup, html: str) -> str:
    """提取发布日期。"""
    # 1. 从 meta 标签
    for meta_name in ["article:published_time", "publishdate", "publish_date", "date"]:
        meta = soup.find("meta", attrs={"property": meta_name}) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            return meta["content"]
    # 2. 从正文正则
    body_text = soup.get_text()[:5000]
    for pattern in DATE_PATTERNS:
        m = re.search(pattern, body_text)
        if m:
            return m.group(1)
    return ""


def extract_content(soup: BeautifulSoup) -> tuple[str, list[dict]]:
    """提取正文和表格。返回 (正文 markdown, 表格列表)。"""
    # 找正文容器
    article = None
    for sel in ARTICLE_SELECTORS:
        article = soup.select_one(sel)
        if article:
            break
    if not article:
        article = soup.body or soup

    # 提取表格
    tables = []
    for i, table in enumerate(article.find_all("table")):
        rows = []
        for tr in table.find_all("tr"):
            cells = []
            for cell in tr.find_all(["td", "th"]):
                cells.append(cell.get_text(strip=True))
            if cells:
                rows.append(cells)
        if rows:
            tables.append({"index": i, "columns": rows[0] if rows else [], "rows": rows[1:] if len(rows) > 1 else []})

    # 提取正文文本（保留段落结构）
    # 移除 script/style/nav
    for tag in article.find_all(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    paragraphs = []
    for p in article.find_all(["p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"]):
        text = p.get_text(strip=True)
        # v1.0.2 修复：删掉跨整个正文的全局去重（not in paragraphs），
        # 公告中多处出现的固定语句（如"特此公告"）应保留每一处；
        # 仅保留下方的相邻去重循环。
        if text and len(text) > 1:
            # 判断是否标题
            if p.name and p.name.startswith("h"):
                level = int(p.name[1])
                paragraphs.append(f"{'#' * level} {text}")
            else:
                paragraphs.append(text)

    # 去重相邻重复
    deduped = []
    for p in paragraphs:
        if not deduped or deduped[-1] != p:
            deduped.append(p)

    content = "\n\n".join(deduped)
    return content, tables


def download_pdf(url: str, output_path: str) -> bool:
    """下载公告 PDF。"""
    r = fetch_url(url)
    if r and r.status_code == 200:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(r.content)
        print(f"[crawl] ✓ PDF 已下载: {output_path} ({len(r.content)} bytes)")
        return True
    return False


def crawl(url: str, download_pdf_path: str = "") -> dict:
    """抓取公告页面，返回结构化结果。"""
    # 1. robots.txt 检查
    if not check_robots(url):
        return {"error": "robots.txt 禁止抓取", "url": url}

    # 2. 限频
    time.sleep(1)

    # 3. 抓取
    print(f"[crawl] 抓取: {url}")
    r = fetch_url(url)
    if not r:
        return {"error": "抓取失败", "url": url}

    html = r.text
    soup = BeautifulSoup(html, "lxml")

    # 4. 提取
    title = extract_title(soup)
    date = extract_date(soup, html)
    content, tables = extract_content(soup)

    # 5. 提取 PDF 链接
    pdf_links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.lower().endswith(".pdf"):
            pdf_links.append(urljoin(url, href))

    # 6. 下载 PDF（如果指定）
    pdf_path = ""
    if download_pdf_path and pdf_links:
        download_pdf(pdf_links[0], download_pdf_path)
        pdf_path = download_pdf_path
    elif download_pdf_path and url.lower().endswith(".pdf"):
        download_pdf(url, download_pdf_path)
        pdf_path = download_pdf_path

    # 7. 提取证券代码
    stock_code = ""
    code_match = re.search(r"\b(\d{6})\b", title + " " + content[:1000])
    if code_match:
        stock_code = code_match.group(1)

    result = {
        "url": url,
        "title": title,
        "publish_date": date,
        "stock_code": stock_code,
        "content_markdown": content,
        "tables": tables,
        "pdf_links": pdf_links,
        "downloaded_pdf": pdf_path,
        "crawl_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "content_length": len(content),
    }

    print(f"[crawl] ✓ 提取完成: 标题={title[:50]}... 日期={date} 正文={len(content)}字 表格={len(tables)}个")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="公告页面静态爬虫")
    parser.add_argument("--url", required=True, help="公告页面 URL")
    parser.add_argument("--output", required=True, help="输出 JSON 路径")
    parser.add_argument("--download-pdf", default="", help="若页面含 PDF 链接，下载到此路径")
    args = parser.parse_args()

    result = crawl(args.url, args.download_pdf)

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"[crawl] 结果已保存: {args.output} ({len(json.dumps(result, ensure_ascii=False))} 字符)")
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
