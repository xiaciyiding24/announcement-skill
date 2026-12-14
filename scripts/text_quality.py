#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文本质量共享工具（乱码检测 / 中文数字日期 / 日期提取 / CJK 统计）。

被 audit_announcement.py 与 audit_document.py 共用，无第三方依赖，纯标准库。

主要能力：
1. detect_mojibake(text)   —— 6 种手法检测乱码，含反向重解码验证与修复建议
2. suggest_repair(frag)    —— 对疑似乱码片段给出"可能的正确文本"（只建议，不改文件）
3. cn_numeral_to_int(s)    —— 中文数字转阿拉伯数字（二〇二六→2026，三十→30，廿→20）
4. parse_date_loose(s)     —— 宽松日期解析，支持中文数字日期（公告落款最常见写法）
5. find_all_dates(text)    —— 全量提取日期（返回行号 / 原文 / date 对象 / 是否有效）
6. cjk_ratio(text)         —— CJK 字符占比
"""
from __future__ import annotations

import re
import sys
from datetime import date
from typing import Any

# 禁止运行时生成 .pyc 缓存文件（降低技能包体积）
sys.dont_write_bytecode = True

# --------------------------------------------------------------------------- #
# 一、CJK 与字符统计
# --------------------------------------------------------------------------- #

CJK_RANGES = (
    (0x4E00, 0x9FFF),    # CJK 统一表意文字
    (0x3400, 0x4DBF),    # 扩展 A
    (0x3000, 0x303F),    # CJK 标点
    (0xFF00, 0xFFEF),    # 全角字符
)


def is_cjk(ch: str) -> bool:
    """判断单字符是否属于 CJK（含中文标点与全角符号）。"""
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in CJK_RANGES)


def cjk_ratio(text: str) -> float:
    """CJK 字符在非空白字符中的占比，空文本返回 0.0。"""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if is_cjk(c)) / len(chars)


# --------------------------------------------------------------------------- #
# 二、中文数字
# --------------------------------------------------------------------------- #

CN_DIGITS = {
    "〇": 0, "零": 0, "○": 0, "０": 0,
    "一": 1, "壹": 1, "二": 2, "贰": 2, "两": 2,
    "三": 3, "叁": 3, "四": 4, "肆": 4, "五": 5, "伍": 5,
    "六": 6, "陆": 6, "七": 7, "柒": 7, "八": 8, "捌": 8,
    "九": 9, "玖": 9,
}
CN_UNITS = {"十": 10, "拾": 10, "廿": 20, "卅": 30}

# 中文数字字符全集（用于正则字符类）
CN_NUM_CHARS = "".join(sorted(set(CN_DIGITS) | set(CN_UNITS)))


def cn_numeral_to_int(s: str) -> int | None:
    """中文数字串转整数。

    支持两种形态：
    - 逐位读法（年份）：二〇二六 → 2026、一九九八 → 1998
    - 计数读法（月/日）：十 → 10、十五 → 15、三十一 → 31、廿八 → 28

    无法解析时返回 None（不抛异常）。
    """
    if not s:
        return None
    s = s.strip()
    if not s:
        return None
    # 已经是阿拉伯数字
    if s.isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    # 全部字符必须是已知中文数字
    if any(c not in CN_DIGITS and c not in CN_UNITS for c in s):
        return None

    # 形态 1：不含单位字符，且长度 >= 2 → 逐位读法（年份 二〇二六）
    if all(c in CN_DIGITS for c in s):
        if len(s) == 1:
            return CN_DIGITS[s]
        return int("".join(str(CN_DIGITS[c]) for c in s))

    # 形态 2：含 十/廿/卅 的计数读法
    total = 0
    pending = 0        # 单位前累积的数字
    has_value = False
    for c in s:
        if c in CN_DIGITS:
            pending = pending * 10 + CN_DIGITS[c]
            has_value = True
        else:
            unit = CN_UNITS[c]
            if unit == 10:
                # 十 / 拾：前面无数字视作 1（十五 = 15）
                total += (pending if pending else 1) * 10
            else:
                # 廿 / 卅：本身就是 20 / 30，前面不应有数字
                if pending:
                    return None
                total += unit
            pending = 0
            has_value = True
    total += pending
    return total if has_value else None


# --------------------------------------------------------------------------- #
# 三、日期解析
# --------------------------------------------------------------------------- #

_CN = re.escape(CN_NUM_CHARS)

# 阿拉伯数字日期：2026年7月30日 / 2026-07-30 / 2026/7/30 / 2026.7.30
ARABIC_DATE_RE = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
    r"|(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
)
# 中文数字日期：二〇二六年七月三十日（公告落款最常见写法）
CN_DATE_RE = re.compile(
    rf"([{_CN}]{{2,4}})\s*年\s*([{_CN}\d]{{1,3}})\s*月\s*([{_CN}\d]{{1,3}})\s*日"
)
# 混合：2026年七月三十日 / 二〇二六年7月30日 也能被上面两条之一覆盖大部分场景，
# 这里补一条"阿拉伯年 + 中文月日"
MIXED_DATE_RE = re.compile(
    rf"(\d{{4}})\s*年\s*([{_CN}]{{1,3}})\s*月\s*([{_CN}]{{1,3}})\s*日"
)

# 年月（无日）：2026年7月 / 二〇二六年七月 —— 用于格式统计，不产出 date
YEAR_MONTH_RE = re.compile(rf"(?:\d{{4}}|[{_CN}]{{2,4}})\s*年\s*(?:\d{{1,2}}|[{_CN}]{{1,3}})\s*月(?!\s*(?:\d|[{_CN}]))")

MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _mk_date(y: Any, m: Any, d: Any) -> tuple[date | None, bool]:
    """构造日期。返回 (date 或 None, 是否为合法日期)。

    非法日期（如 2 月 30 日）返回 (None, False)，供 DATE-004 报错使用。
    """
    yi = cn_numeral_to_int(str(y)) if not str(y).isdigit() else int(y)
    mi = cn_numeral_to_int(str(m)) if not str(m).isdigit() else int(m)
    di = cn_numeral_to_int(str(d)) if not str(d).isdigit() else int(d)
    if yi is None or mi is None or di is None:
        return None, False
    if not (1000 <= yi <= 9999):
        return None, False
    try:
        return date(yi, mi, di), True
    except ValueError:
        return None, False


def parse_date_loose(text: str) -> date | None:
    """从文本中提取第一个可解析日期（含中文数字日期），失败返回 None。"""
    for _, _, dt, ok in _scan_dates(text):
        if ok and dt is not None:
            return dt
    return None


def _scan_dates(text: str) -> list[tuple[int, str, date | None, bool]]:
    """扫描文本中的所有日期，返回 [(字符偏移, 原文, date|None, 是否合法)]。"""
    if not text:
        return []
    found: list[tuple[int, str, date | None, bool]] = []
    seen_spans: list[tuple[int, int]] = []

    def overlaps(a: int, b: int) -> bool:
        return any(not (b <= s or a >= e) for s, e in seen_spans)

    # 优先级：中文数字日期 > 混合 > 阿拉伯（长匹配优先，避免 "二〇二六年七月三十日" 被拆）
    for pat in (CN_DATE_RE, MIXED_DATE_RE, ARABIC_DATE_RE):
        for m in pat.finditer(text):
            if overlaps(m.start(), m.end()):
                continue
            groups = [g for g in m.groups() if g is not None]
            if len(groups) < 3:
                continue
            dt, ok = _mk_date(groups[0], groups[1], groups[2])
            found.append((m.start(), m.group(0), dt, ok))
            seen_spans.append((m.start(), m.end()))
    found.sort(key=lambda x: x[0])
    return found


def find_all_dates(text: str) -> list[dict]:
    """全量提取日期，带行号。

    返回 [{"line": 行号(1-based), "raw": 原文, "date": date|None,
           "valid": bool, "style": "cn"|"cjk_arabic"|"iso"}]
    """
    if not text:
        return []
    # 预计算每行起始偏移，把字符偏移映射为行号
    line_starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            line_starts.append(i + 1)

    def offset_to_line(off: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= off:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    out = []
    for off, raw, dt, ok in _scan_dates(text):
        if any(c in raw for c in CN_NUM_CHARS):
            style = "cn"          # 含中文数字
        elif "年" in raw:
            style = "cjk_arabic"  # 2026年7月30日
        else:
            style = "iso"         # 2026-07-30
        out.append({"line": offset_to_line(off), "raw": raw,
                    "date": dt, "valid": ok, "style": style})
    return out


# --------------------------------------------------------------------------- #
# 四、乱码检测
# --------------------------------------------------------------------------- #

# 手法 2：经典乱码串（GBK/UTF-8 互串的典型产物）
CLASSIC_GARBLE = ("锟斤拷", "烫烫烫", "屯屯屯", "葺葺葺", "锘匡豢", "杩囨湡")
# 手法 3：UTF-8 被按 Latin-1/CP1252 解读后的特征区间
# 只列 À-ÿ 会漏掉真实乱码里交替出现的 00A0-00BF（ä·æ 之间的 ½¸）与 CP1252
# 高位标点（bytes 0x80-0x9F 解成 ‘’“”–—•…）与 UTF-8 中间字节的 C1 控制区
# U+0080-U+009F（正常文书绝不会出现）。放宽字符集后靠"必须含变音字母"
# 压误报：中文正文里的 …… —— “” 等连续标点不会命中，因为它们不是字母。
LATIN_GARBLE_RE = re.compile(
    r"[\u0080-\u00ff\u0100-\u017f\u02c6\u02dc\u2010-\u203f\u2122]{3,}"
)
LATIN_GARBLE_LETTER_RE = re.compile(
    r"[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff\u0100-\u017f]"
)
# 手法 4：PDF 字形未映射
CID_RE = re.compile(r"\(cid:\d+\)")
# 手法 5：Unicode 私用区
PUA_RE = re.compile(r"[-]+")
# 手法 6：连续替代符号
BOX_RE = re.compile(r"[?？□▯■]{4,}")
# 手法 1：替换符
REPLACEMENT_CHAR = "�"

# 反向重解码尝试的编码对：(错误解码用的编码, 正确的目标编码)
# utf-8 优先：其解码校验最严格，成功即高置信；gb18030 几乎不拒绝任何字节序列，
# 放前面会把本应是 UTF-8 的片段误"修"成生僻汉字。
_REDECODE_PAIRS = (
    ("latin-1", "utf-8"),
    ("cp1252", "utf-8"),
    ("latin-1", "gb18030"),
    ("cp1252", "gb18030"),
)


def suggest_repair(fragment: str) -> str | None:
    """对疑似乱码片段尝试反向重解码，返回"可能的正确文本"或 None。

    只做建议，绝不修改原文件。判定成功的条件：重解码后 CJK 占比 > 0.6
    且不含替换符。
    """
    if not fragment:
        return None
    for wrong_enc, right_enc in _REDECODE_PAIRS:
        try:
            repaired = fragment.encode(wrong_enc).decode(right_enc)
        except (UnicodeEncodeError, UnicodeDecodeError, LookupError):
            continue
        if REPLACEMENT_CHAR in repaired:
            continue
        if cjk_ratio(repaired) > 0.6:
            return repaired
    return None


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def detect_mojibake(text: str) -> list[dict]:
    """检测文本乱码，返回问题列表。

    每项：{"kind": 手法名, "line": 行号, "fragment": 片段（最多 60 字符）,
           "start": 片段在全文中的起始偏移, "chars": 片段完整长度,
           "confidence": "高"|"中", "repair_hint": 可能的正确文本或 ""}

    `fragment` 为控制报告体积做了截断，`chars` 才是真实长度；统计乱码占比
    必须用 `chars`/`start`，不能用截断后的 `fragment`。
    """
    if not text:
        return []
    issues: list[dict] = []

    def add(kind: str, offset: int, frag: str, confidence: str) -> None:
        hint = suggest_repair(frag) or ""
        if hint:
            confidence = "高"
        issues.append({
            "kind": kind,
            "line": _line_of(text, offset),
            "fragment": frag[:60],
            "start": offset,
            "chars": len(frag),
            "confidence": confidence,
            "repair_hint": hint[:60],
        })

    # 手法 1：U+FFFD 替换符
    for m in re.finditer(re.escape(REPLACEMENT_CHAR) + "+", text):
        add("替换符(U+FFFD)", m.start(), m.group(0), "高")

    # 手法 2：经典乱码串
    for token in CLASSIC_GARBLE:
        for m in re.finditer(re.escape(token), text):
            add("经典乱码串", m.start(), m.group(0), "高")

    # 手法 3：UTF-8→Latin-1 误解特征（必须含变音字母 + 上下文 300 字符内有 CJK）
    for m in LATIN_GARBLE_RE.finditer(text):
        frag = m.group(0)
        if not LATIN_GARBLE_LETTER_RE.search(frag):
            continue    # 纯标点连串（…… —— “”）是正常中文排版，不是乱码
        ctx = text[max(0, m.start() - 150): m.end() + 150]
        if cjk_ratio(ctx) > 0.1 or suggest_repair(frag):
            add("编码误解(Latin-1)", m.start(), frag, "中")

    # 手法 4：PDF 字形未映射
    for m in CID_RE.finditer(text):
        add("字形未映射(cid)", m.start(), m.group(0), "高")

    # 手法 5：Unicode 私用区
    for m in PUA_RE.finditer(text):
        add("私用区字符", m.start(), m.group(0), "中")

    # 手法 6：连续替代符号
    for m in BOX_RE.finditer(text):
        add("连续替代符号", m.start(), m.group(0), "中")

    return issues


def mojibake_ratio(text: str) -> float:
    """乱码字符数占全文非空白字符数的比例（供 PDF 乱码率阈值判断）。

    按字符位去重统计：`fragment` 是截断到 60 字符的展示文本，直接累加会把
    一段 5000 字符的乱码算成 60，导致整份乱码文件的比率永远过不了阈值。
    """
    total = sum(1 for c in text if not c.isspace())
    if not total:
        return 0.0
    hits = detect_mojibake(text)
    if not hits:
        return 0.0
    mask = bytearray(len(text))
    for it in hits:
        start = it.get("start")
        if start is None:
            continue
        for k in range(start, min(len(text), start + it.get("chars", 0))):
            mask[k] = 1
    bad = sum(1 for k, c in enumerate(text) if mask[k] and not c.isspace())
    return min(1.0, bad / total)
