#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""announcement-skill 技能上传包构建器（含发布前形状闸）。

用法：
    py -3.14 build_skill_zip.py            # 只跑闸，不打包
    py -3.14 build_skill_zip.py --zip      # 跑闸 + 出 zip（落在包外）
    py -3.14 build_skill_zip.py --zip --verify   # 出 zip 后解压到包外做端到端自证

任何入口都会先清掉源码树里的 __pycache__/*.pyc：按文件夹上传时这些东西也会被
计入文件数，scripts/ 有 30+ 模块，一次 import 就足以把包顶过 200 项。
注意：请上传本脚本产出的 zip，不要把源码文件夹自己压缩上传。

为什么要这道闸：技能上传器解析 SKILL.md 时用的是朴素的 `---` 切分 + 行级
`key: value` 提取，且不是一次校验全部而是串行报第一个错。v1.3.0 曾因整份
SKILL.md 是 CRLF 行尾（首行 `---\r\n`）被判成"缺少必填字段 name/description"——
字段其实都在，只是分隔符没被认出来。所以这里把解析器会踩的坑逐项硬断言，
而不是只测 yaml.safe_load。3MB / 6144B / 32KB 是本包自设的安全边际（平台
不在上传前公布阈值），不是官方公示的硬约束。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "announcement-skill"
OUT_DIR = ROOT.parent

SKILL_MD = ROOT / "SKILL.md"
PY = sys.executable

ALLOWED_DIRS = ("scripts", "templates", "rules", "references", "presets", "fonts")
ROOT_FILES = ("SKILL.md", "package.json", "pyproject.toml", "requirements.txt", "setup.sh", "LICENSE")
DEV_ONLY = ("build_skill_zip.py", "build_expert_package.py", "make_avatar.py",
            "clean.py", "README.md", "CHANGELOG.md", ".gitignore", "pytest.ini",
            "cordis.patch.yml", "icon.svg", ".gitattributes")
# DSH bundle 的目录与资产不进入旧 WorkBuddy 上传 zip。
DEV_ONLY_DIRS = ("agents", ".codebuddy-plugin", "avatars", "skills", "_avatar_assets",
                 "docs", "locale", "skill", "assets")
BANNED_DIRS = ("__pycache__", "library", "output", "tests", "data", "node_modules",
               ".git", ".pytest_cache", ".venv", "venv", "dist", "build")
TEXT_EXT = {".md", ".py", ".json", ".js", ".sh", ".toml", ".txt", ".yaml", ".ini"}

REQUIRED_FM = ("name", "display_name", "display_name_en", "description",
               "description_zh", "description_en", "version", "author")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
DESC_MIN, DESC_MAX = 80, 1024
FM_BYTE_CAP = 6144
# 官方文档未设 SKILL.md 字节上限；32KB 是本仓库自设的防截断闸。
# v1.5.1 补 examples 双语 + @references 规范引用 + 资源约定后正文已达 32.2KB，
# 只余 0.5KB 会让后续任何一次说明补充都误报，因此放宽到 40KB 并保留提示。
SKILL_MD_BYTE_CAP = 40960
SKILL_MAX_BYTES = 3 * 1024 * 1024
# 上传要求：技能包文件数必须严格少于 200。留 1 个余量，达到 200 即判失败。
FILE_CAP = 200

MIN_COUNTS = {"scripts": 30, "templates": 90, "rules": 8, "references": 11,
              "presets": 3, "fonts": 1}

results: list[tuple[str, str]] = []


def ok(label: str, detail: str = "") -> None:
    results.append((label, detail))
    print("  ✅ %s%s" % (label, (" — " + detail) if detail else ""))


def fail(msg: str) -> None:
    print("  ❌ %s" % msg)
    raise SystemExit(msg)


# ---------------------------------------------------------------- 形状闸

def check_skill_md_shape() -> dict:
    """复刻上传器的朴素解析器，逐项断言 SKILL.md 的形状。"""
    if not SKILL_MD.exists():
        fail("缺 SKILL.md")
    raw = SKILL_MD.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        fail("SKILL.md 带 BOM，首行分隔符会被解析器漏掉")
    if b"\r" in raw:
        fail("SKILL.md 含 CR（CRLF 行尾）：首行 `---\\r\\n` 会让 frontmatter "
             "整块识别失败，报成缺少必填字段。请全文转 LF")
    if not raw.endswith(b"\n"):
        fail("SKILL.md 结尾缺换行")
    text = raw.decode("utf-8")
    if not text.startswith("---\n"):
        fail("SKILL.md 首行必须是单独的 ---")

    parts = text.split("---", 2)
    if len(parts) != 3:
        fail("按 '---' 切分得不到 3 段，frontmatter 分隔符异常")
    fm = parts[1]
    if "---" in fm:
        fail("frontmatter 内部含 '---' 子串")
    if len(fm.encode("utf-8")) > FM_BYTE_CAP:
        fail("frontmatter %dB 超过自设上限 %dB（超限可能被静默截断成\"正文无法解析\"）"
             % (len(fm.encode("utf-8")), FM_BYTE_CAP))
    body = parts[2]
    if len(raw) > SKILL_MD_BYTE_CAP:
        fail("SKILL.md %dB 超过自设上限 %dB，请把长文下沉 references/"
             % (len(raw), SKILL_MD_BYTE_CAP))
    if len(body.strip()) < 2000:
        fail("正文过短（%d 字符），疑似内容被截断" % len(body.strip()))

    fields: dict = {}
    list_field = None
    for line in fm.strip("\n").split("\n"):
        if line.startswith((" ", "\t", "#")):
            fail("frontmatter 有缩进行或注释行，朴素行解析器会漏字段：%r" % line)
        if line.startswith("- "):
            # 官方示例的 examples_zh/en 是无缩进 YAML 数组（"- \"案例\""）。
            # 朴素解析器遇到无归属的 "- " 行会判成非 key:value，这里显式放行。
            if list_field is None:
                fail("frontmatter 出现无归属的列表项：%r" % line)
            fields.setdefault(list_field + "__items", []).append(
                line[2:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            fail("frontmatter 有非 key:value 行：%r" % line)
        key, val = line.split(":", 1)
        key, val = key.strip(), val.strip()
        list_field = key if key in ("examples_zh", "examples_en") and not val else None
        if val in (">", "|", ">-", "|-", ">+", "|+"):
            fail("字段 %s 用了块标量（%s），上传器按单行取值会读成空——改成单行明文"
                 % (key, val))
        if key in fields:
            fail("frontmatter 重复键：%s" % key)
        fields[key] = val.strip('"').strip("'")

    missing = [k for k in REQUIRED_FM if not fields.get(k)]
    if missing:
        fail("SKILL.md 缺上传必填字段：%s（必填 %s）" % (missing, "/".join(REQUIRED_FM)))
    OPTIONAL_FM = {"examples_zh", "examples_en", "allowed-tools"}
    unknown = [k for k in fields
               if k not in REQUIRED_FM and k not in OPTIONAL_FM
               and not k.endswith("__items")]
    if unknown:
        print("     · 额外字段（平台会忽略，不影响上传）：%s" % ", ".join(unknown))

    if not NAME_RE.fullmatch(fields["name"]):
        fail("name %r 不符合 [a-z0-9][a-z0-9-]{0,63}" % fields["name"])
    if fields["name"] != NAME:
        fail("name %r 与包名 %r 不一致（zip 顶层目录名必须等于 name）" % (fields["name"], NAME))
    desc = fields["description"]
    if not DESC_MIN <= len(desc) <= DESC_MAX:
        fail("description 明文 %d 字符，应在 %d–%d 之间" % (len(desc), DESC_MIN, DESC_MAX))
    if "<" in desc or ">" in desc:
        fail("description 含 < > 角括号，可能被当 HTML 剥掉")
    for key in ("description", "description_zh", "description_en"):
        if '"' in fields[key]:
            fail("字段 %s 内含半角双引号，单行取值会截断" % key)

    try:
        import yaml
        parsed = yaml.safe_load(fm)
        if not isinstance(parsed, dict):
            fail("frontmatter 不是 YAML 映射")
        ok("形状闸（LF/BOM/分隔符/8 必填/块标量/长度）+ 真 YAML 双解析",
           "fm=%dB SKILL.md=%dB" % (len(fm.encode("utf-8")), len(raw)))
    except ImportError:
        ok("形状闸（LF/BOM/分隔符/8 必填/块标量/长度）", "本机无 pyyaml，跳过双解析")
    return fields


# ---------------------------------------------------------------- 版本与数字

def check_version_chain(fields: dict) -> str:
    version = fields["version"].strip('"')
    seen = {"SKILL.md": version}
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    seen["package.json"] = pkg.get("version", "")
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', toml, re.M)
    seen["pyproject.toml"] = m.group(1) if m else ""
    first = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()[0]
    m = re.search(r"v(\d+\.\d+\.\d+)", first)
    seen["requirements.txt"] = m.group(1) if m else ""
    mcpt = (ROOT / "scripts" / "mcp_server.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', mcpt, re.M)
    seen["mcp_server.VERSION"] = m.group(1) if m else ""
    if set(seen.values()) != {version}:
        fail("版本链不一致：%s" % seen)
    ok("版本链五处一致", version)
    return version


def check_tool_count_claim(fields: dict) -> int:
    """文档里的 28 个工具必须与 mcp_server 的 TOOL_DEFS 实数对得上。"""
    mcpt = (ROOT / "scripts" / "mcp_server.py").read_text(encoding="utf-8")
    block = mcpt.split("TOOL_DEFS = [", 1)
    if len(block) != 2:
        fail("mcp_server.py 里找不到 TOOL_DEFS")
    names = re.findall(r'\(\s*"([a-z_0-9]+)"\s*,', block[1].split("\n]", 1)[0])
    if len(names) != len(set(names)):
        fail("TOOL_DEFS 有重名工具：%s" % names)
    claimed = set(re.findall(r"`([a-z_0-9]+)`", SKILL_MD.read_text(encoding="utf-8")))
    missing = [n for n in names if n not in claimed]
    if missing:
        fail("SKILL.md 未列出这些 MCP 工具：%s" % missing)
    for num in set(re.findall(r"(\d+) 个(?:标准 MCP )?工具",
                              SKILL_MD.read_text(encoding="utf-8"))):
        if int(num) != len(names):
            fail("SKILL.md 声称 %s 个工具，实际 TOOL_DEFS 有 %d 个" % (num, len(names)))
    ok("MCP 工具数文档↔代码对账", "%d 个" % len(names))
    return len(names)


# ---------------------------------------------------------------- 技能规范（docs/skill）

def check_skill_spec(fields: dict) -> None:
    """按 https://open.workbuddy.cn/docs/skill 核对 frontmatter 与资源约定。"""
    text = SKILL_MD.read_text(encoding="utf-8")

    # 1) description 必须写清用途 + 触发场景（不是泛泛的"很好用的工具"）
    desc = fields["description"]
    if not re.search(r"当用户|需要.{0,20}时|use when|when the user", desc):
        fail("description 没写触发场景（应含「当用户…时」等触发词）")
    if not re.search(r"时使用|使用本技能|use this skill", desc):
        fail("description 没写清什么情况下调用本技能")

    # 2) examples_zh / examples_en：字符串数组，数量对应，能展示在「试试这样用」
    for key in ("examples_zh", "examples_en"):
        items = fields.get(key + "__items", [])
        if len(items) < 3:
            fail("%s 应至少 3 条 YAML 数组项，实际 %d 条" % (key, len(items)))
    if len(fields["examples_zh__items"]) != len(fields["examples_en__items"]):
        fail("examples_zh / examples_en 条数不对应")

    # 3) references 统一用 @references/ 引用，覆盖全部文件，零死链
    refs = {p.name for p in (ROOT / "references").glob("*.md")}
    cited = set(re.findall(r"@references/([A-Za-z0-9_.\-]+\.md)", text))
    missing_cite = sorted(refs - cited)
    if missing_cite:
        fail("references/ 里的文件未在正文用 @references/ 引用：%s" % missing_cite)
    dead = sorted(cited - refs)
    if dead:
        fail("正文引用了不存在的参考文档：%s" % dead)
    plain = sorted(set(re.findall(r"(?<![@\w])references/[A-Za-z0-9_.\-]+\.md", text)))
    if plain:
        fail("参考引用必须用 @references/ 前缀，发现 %d 处裸引用：%s"
             % (len(plain), plain[:3]))

    # 4) scripts 调用命令与参数已在正文声明
    for script in ("env_check.py", "chat_generate.py", "audit_announcement.py",
                   "mcp_server.py"):
        if "scripts/" + script not in text:
            fail("SKILL.md 未声明脚本 scripts/%s 的调用方式" % script)

    # 5) templates 用途与路径已说明
    if "templates/" not in text or "`templates/`" not in text:
        fail("SKILL.md 未说明 templates/ 的用途与路径")

    # 6) allowed-tools 是可选字段；若填写必须是逗号分隔的工具列表
    if "allowed-tools" in fields:
        val = fields["allowed-tools"]
        if not re.fullmatch(r"[\w.\-]+(?:\s*,\s*[\w.\-]+)*", val):
            fail("allowed-tools 必须是逗号分隔的工具列表：%r" % val)

    ok("技能规范闸（触发词 / examples 双语 / @references 覆盖 / 资源约定）",
       "examples=%d+%d refs=%d" % (len(fields["examples_zh__items"]),
                                   len(fields["examples_en__items"]), len(refs)))


# ---------------------------------------------------------------- 收集

def is_banned(rel: str) -> bool:
    parts = rel.replace(os.sep, "/").split("/")
    if any(p in BANNED_DIRS or p == "__pycache__" or p.startswith(".") for p in parts[:-1]):
        return True
    leaf = parts[-1]
    if leaf.endswith(".pyc") or leaf.startswith("."):
        return True
    if Path(leaf).suffix.lower() not in TEXT_EXT:
        return True
    return False


def collect() -> list[str]:
    names: list[str] = []
    for fn in sorted(os.listdir(ROOT)):
        full = ROOT / fn
        if full.is_file():
            if fn in ROOT_FILES:
                names.append(fn)
            elif fn in DEV_ONLY:
                continue
            else:
                fail("技能包根出现未归类文件：%s（先确认它是运行时必需还是开发件）" % fn)
        elif full.is_dir():
            if fn in ALLOWED_DIRS:
                for dirpath, dirnames, filenames in os.walk(full):
                    dirnames[:] = sorted(d for d in dirnames
                                         if d not in BANNED_DIRS and not d.startswith("."))
                    for f in sorted(filenames):
                        rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
                        if is_banned(rel):
                            continue
                        names.append(rel)
            elif fn in BANNED_DIRS or fn in DEV_ONLY_DIRS:
                continue
            else:
                fail("技能包根出现未归类目录：%s" % fn)
    return names


def check_doc_links(rels: list[str]) -> None:
    """正文与参考文档里点名的包内路径必须真实存在（changelog 是历史记录，豁免）。

    沙箱评测时 agent 会照着文档里的路径去读文件，死链等于让它凭空找一份不存在的
    说明书，直接拖垮任务完成度。
    """
    cited: dict[str, set[str]] = {}
    for r in rels:
        if not r.endswith(".md") or r == "references/changelog.md":
            continue
        text = (ROOT / r).read_text(encoding="utf-8")
        for name in re.findall(r"references/([A-Za-z0-9_.\-]+\.md)", text):
            cited.setdefault("references/" + name, set()).add(r)
        for name in re.findall(r"scripts/([A-Za-z0-9_.\-]+\.(?:py|js))", text):
            cited.setdefault("scripts/" + name, set()).add(r)
    have = set(rels)
    dead = {p: sorted(src) for p, src in cited.items() if p not in have}
    if dead:
        fail("文档点到包外不存在的文件：%s"
             % "; ".join("%s ← %s" % (p, ",".join(s)) for p, s in sorted(dead.items())[:6]))
    ok("文档↔包内路径自洽", "%d 个被引用路径全部命中" % len(cited))


def check_content(rels: list[str]) -> None:
    if len(rels) >= FILE_CAP:
        fail("技能包 %d 个文件，达到自设上限 %d（要求严格少于 200；该收的收，该拆的拆）"
             % (len(rels), FILE_CAP))
    per: dict[str, int] = {}
    for r in rels:
        top = r.split("/")[0]
        per[top] = per.get(top, 0) + 1
        depth = r.count("/")
        if depth > 1:
            fail("目录层级超过两级：%s（上传器只收 根/一级目录/文件）" % r)
    for d, need in MIN_COUNTS.items():
        if per.get(d, 0) < need:
            fail("%s/ 只有 %d 个文件，低于基线 %d（疑似漏收或目录被清空）"
                 % (d, per.get(d, 0), need))
    total = sum(len((ROOT / r).read_bytes()) for r in rels)
    if total > SKILL_MAX_BYTES:
        fail("未压缩体积 %.2fMB 超过自设上限 3MB" % (total / 1048576))
    for r in rels:
        head = (ROOT / r).read_bytes()[:1024]
        if b"\x00" in head:
            fail("二进制文件禁入技能上传包：%s" % r)
        if b"\r\n" in head and r.endswith(".md"):
            fail("Markdown 含 CRLF，frontmatter 解析会失败：%s" % r)
    ok("白名单收集 %d 项 / 两级深度 / 零二进制 / %.0fKB" % (len(rels), total / 1024),
       " ".join("%s=%d" % (d, per.get(d, 0)) for d in ALLOWED_DIRS))
    ok("文件数 < %d（留 %d 个余量）" % (FILE_CAP, FILE_CAP - len(rels)))


# ---------------------------------------------------------------- 打包与自证

def build_zip(version: str, rels: list[str]) -> Path:
    out = OUT_DIR / ("%s-skill-%s.zip" % (NAME, version))
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in rels:
            zf.write(ROOT / rel, "%s/%s" % (NAME, rel))
    with zipfile.ZipFile(out) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        if len(names) != len(rels):
            fail("zip 条目数 %d != 收集数 %d" % (len(names), len(rels)))
        if "%s/SKILL.md" % NAME not in names:
            fail("zip 根缺 SKILL.md")
        if {n.split("/")[0] for n in names} != {NAME}:
            fail("zip 必须单一顶层目录 %s/" % NAME)
        size = out.stat().st_size
        if size > SKILL_MAX_BYTES:
            fail("zip %.2fMB 超过 3MB" % (size / 1048576))
    ok("出包（单一顶层/根 SKILL.md/条目齐）", "%s %d 项 %.0fKB" % (out, len(names), size / 1024))
    return out


def verify(out: Path, version: str, tool_count: int) -> None:
    """解压到包外用绝对 Windows 路径跑一遍，源目录绿不代表包绿。"""
    tmp = Path(tempfile.mkdtemp(prefix="as-skill-verify-"))
    try:
        dest = tmp / "unz"
        with zipfile.ZipFile(out) as zf:
            zf.extractall(dest)
        top = dest / NAME
        if not top.exists():
            fail("解压后找不到顶层 %s/" % NAME)
        raw = (top / "SKILL.md").read_bytes()
        if b"\r" in raw or raw[:3] == b"\xef\xbb\xbf":
            fail("包内 SKILL.md 有 CR 或 BOM")
        parts = raw.decode("utf-8").split("---", 2)
        if len(parts) != 3:
            fail("包内 SKILL.md 分隔符异常")
        fm = parts[1]
        miss = [k for k in REQUIRED_FM
                if not re.search(r"^%s:\s*[^\s>]" % re.escape(k), fm, re.M)]
        if miss:
            fail("包内 SKILL.md 缺字段：%s" % miss)
        ok("包内 SKILL.md 形状复验", "8 必填字段全部单行可读")

        # 运行期残留要在"跑东西之前"查：compileall 与冒烟本身就会生成 __pycache__
        leftover = sorted(str(p.relative_to(top)) for p in top.rglob("*")
                          if p.suffix == ".pyc" or p.name in {"__pycache__", "library", "output"})
        if leftover:
            fail("包内出现运行期残留：%s" % leftover[:10])
        ok("包内无运行期残留")

        rec = subprocess.run([PY, "-m", "compileall", "-q", str(top / "scripts")],
                             capture_output=True, text=True)
        if rec.returncode != 0:
            fail("包内 scripts/ 语法编译失败：%s" % rec.stdout[-500:])
        ok("包内 scripts/ compileall")

        chk = subprocess.run([PY, str(top / "scripts" / "mcp_server.py"), "check"],
                             capture_output=True, text=True, cwd=str(top))
        try:
            data = json.loads(chk.stdout)
        except Exception:
            fail("mcp_server check 输出非 JSON：%r / stderr=%r" % (chk.stdout[-300:], chk.stderr[-300:]))
        if data.get("tool_count") != tool_count or data.get("version") != version:
            fail("包内 MCP 自检异常：tool_count=%s version=%s（应为 %s / %s）"
                 % (data.get("tool_count"), data.get("version"), tool_count, version))
        bad_mods = {k: v for k, v in data.get("module_import", {}).items() if v != "ok"}
        if bad_mods:
            fail("包内有模块导入失败：%s" % bad_mods)
        ok("包内 mcp_server check（%d 工具 / %d 模块可导入）"
           % (tool_count, len(data.get("module_import", {}))))

        payload = {"company_name": "测试生物技术股份有限公司", "stock_code": "000001",
                   "stock_abbreviation": "测试生物", "announcement_no": "2026-045",
                   "report_period": "2026 年 1 月 1 日至 2026 年 6 月 30 日",
                   "publish_date": "2026-07-15", "forecast_type": "预增",
                   "net_profit_min": "5000", "net_profit_max": "6500",
                   "prior_year_net_profit": "3000",
                   "yoy_change_min": "66", "yoy_change_max": "116",
                   "deducted_profit_min": "4500", "deducted_profit_max": "5800",
                   "reason_explanation": "报告期内主营业务收入同比增长，产品毛利率提升。",
                   "risk_warning": "本预告为初步测算结果，具体财务数据以正式报告为准。",
                   "audit_status": "未经审计"}
        datafile = tmp / "data.json"
        datafile.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        genfile = tmp / "gen.md"
        gen = subprocess.run(
            [PY, str(top / "scripts" / "chat_generate.py"), "--template",
             "listed-company-performance-forecast", "--data", str(datafile),
             "--output", str(genfile)],
            capture_output=True, text=True, encoding="utf-8", cwd=str(tmp))
        if gen.returncode != 0 or not genfile.exists() or genfile.stat().st_size < 800:
            fail("包内生成冒烟失败：rc=%s out=%r err=%r"
                 % (gen.returncode, (gen.stdout or "")[-400:], (gen.stderr or "")[-400:]))
        leftover = sorted(set(re.findall(r"\$\{\w+", genfile.read_text(encoding="utf-8"))))
        if leftover:
            fail("包内生成残留占位符（COMP-001）：%s" % leftover)
        ok("包内公告生成端到端", "%d 字节，无残留占位符" % genfile.stat().st_size)

        aud = subprocess.run(
            [PY, str(top / "scripts" / "audit_announcement.py"), "--input", str(genfile),
             "--template", "listed-company-performance-forecast"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(tmp))
        # 审核对"不通过"返回非 0 是设计行为，这里只断言报告成形
        if "结论" not in (aud.stdout or "") or "统计" not in (aud.stdout or ""):
            fail("包内审核报告不完整：rc=%s out=%r err=%r"
                 % (aud.returncode, (aud.stdout or "")[-400:], (aud.stderr or "")[-400:]))
        ok("包内合规审核端到端", "报告含结论与统计")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def clean_source() -> int:
    """删除源码树里的字节码缓存与钩子状态（不碰 library/、output/ 等用户数据）。

    上传器若按"文件夹"收包，__pycache__ 里的 .pyc 也会被计入文件数；本包里
    scripts/ 就有 30+ 个模块，一次 import 就能把 175 项顶过 200。
    .mimosa 是 ZCode Mimosa 安全钩子按被编辑文件目录写入的会话状态（JSON+.source），
    每个会话编辑都会再生——必须与缓存一起清，否则按文件夹上传会被平台拒收。
    """
    removed = 0
    for dirpath, dirnames, filenames in os.walk(ROOT, topdown=False):
        for d in list(dirnames):
            if d == "__pycache__" or d.endswith(".egg-info") or d == ".mimosa":
                shutil.rmtree(os.path.join(dirpath, d), ignore_errors=True)
                removed += 1
        for fn in filenames:
            if fn.endswith((".pyc", ".pyo")):
                try:
                    os.remove(os.path.join(dirpath, fn))
                    removed += 1
                except OSError:
                    pass
    return removed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", action="store_true", help="通过全部闸后出上传包")
    ap.add_argument("--verify", action="store_true", help="出包后解压到包外做端到端自证")
    ap.add_argument("--clean", action="store_true",
                    help="（已默认执行，保留兼容）打包前清理字节码缓存")
    args = ap.parse_args()

    removed = clean_source()
    if removed:
        print("[clean] 已删除字节码缓存 %d 项" % removed)

    print("[1/7] SKILL.md 形状闸")
    fields = check_skill_md_shape()
    print("[2/7] 版本链")
    version = check_version_chain(fields)
    print("[3/7] 技能规范闸（触发词 / examples / @references / 资源约定）")
    check_skill_spec(fields)
    print("[4/7] 文档数字对账")
    tool_count = check_tool_count_claim(fields)
    print("[5/7] 内容白名单")
    rels = collect()
    check_content(rels)
    print("[6/7] 文档路径自洽")
    check_doc_links(rels)
    print("[7/7] %s" % ("出包" if args.zip else "未出包（加 --zip 生成上传包）"))
    if args.zip:
        out = build_zip(version, rels)
        if args.verify:
            print("[自证] 解压到包外验证")
            verify(out, version, tool_count)
    print("\n共 %d 项检查通过。" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------- 决策块
# LOGGING_AND_COMMENTS_DECISIONS:
# - 只用 print 打进度与 ✅/❌，无 logging 框架：构建闸是一次性 CLI，宿主读退出码即可。
# - 注释集中在模块 docstring（讲清 CRLF 事故与"自设阈值≠平台硬约束"）与形状闸内部，
#   逐行不复述代码在做什么。
# - fail() 直接 SystemExit：串行报错的上传器只会告诉你第一个问题，构建闸必须一次
#   把已知坑全挡在包外，不能容错继续。
