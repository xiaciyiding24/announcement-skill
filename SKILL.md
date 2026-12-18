---
name: announcement-skill
version: 1.6.0
display_name: 公告与合同生成管理
display_name_en: "Announcement & Contract Generator"
author: "Skill of Me"
examples_zh:
- "按上市公司口径起草一份半年度业绩预告，附董事会风险提示和三段式预览"
- "审核这份采购合同，逐条列出风险点、依据和可直接替换的修改条款"
- "从公开源检索我单位的历史公告，挑三份典型存进本地模板库"
examples_en:
- "Draft a half-year performance forecast for a listed company, with board risk warnings and a three-part preview"
- "Audit this procurement contract and list risks clause by clause with evidence and replacement wording"
- "Search public sources for my organization's past announcements and add three representative ones to the template library"
description_zh: "面向各类机构的公告、披露、公文、合同一体化生成与合规管理工具。默认免 API Key：本地模板生成（93 套公告模板、25 类机构）、公开源公告搜索、PDF 与图片本地解析入库、确定性合规审核（措辞、逻辑、格式三引擎）、合同生成与审核、六维风险分析、条款对比、模板库管理、压缩包批量导入，另以 stdio MCP Server 暴露 28 个工具供 agent 直接调用。"
description_en: "Institution-wide tool for generating, searching, parsing, reviewing and managing announcements, disclosures, official documents and contracts. The core flow needs no API key: local template generation (93 announcement templates across 25 institution categories), public-source search, offline PDF and image parsing, deterministic compliance review, contract generation with six-dimension risk analysis and clause diffing, template library management and zip batch import, plus a stdio MCP Server exposing 28 tools."
description: "面向各类机构的公告、披露、公文、合同一体化生成与合规管理工具，默认免 API Key。核心能力：本地模板生成（93 套公告模板、25 类机构）、公开源公告搜索、PDF 与图片本地解析入库、确定性合规审核（措辞、逻辑、格式三引擎）、合同生成、合同审核、六维风险分析、条款对比、模板库管理、压缩包批量导入、Word 与 PDF 排版导出，并以 stdio MCP Server 暴露 28 个工具。当用户需要起草或审核公告、公文、红头文件、信息披露、年报、季报、半年报、业绩预告、董事会决议、股东大会通知、分红派息、招股或募集说明书、基金报告、基金经理变更、政府公告、人事任免、招生简章、司法或拍卖公告、评级报告，或需要采购、销售、服务、劳动、借款、担保、租赁等合同的生成、审核、风险审查与条款比对时使用。"
license: MIT
allowed-tools: Bash, Read, Write, Edit, Glob, Grep
---

# 公告技能 v1.6.0

面向各类机构的**公告、披露、通告、公文、合同**生成、搜索、解析、审核与管理一体化工具。默认采用**免 API Key 核心流程**，适用于起草：

- **公告类**：公告、通报、声明、招标公告、中标公告、业绩预告、董事会决议、股东大会通知、重大事项公告
- **披露类**：年报、季报、半年报、分红派息、招股说明书、募集说明书、城投债发行、基金报告（含基金经理变更）、评级报告、关联交易、增减持、股权激励
- **公文类**：红头文件、规范性文件、人事任免、政府公告、高校招生简章、毕业就业质量报告
- **司法/拍卖**：法院公告、破产公告、拍卖公告、清算公告

覆盖 **25 类机构**：上市公司、民营企业、外资企业、国有企业、城投、互联网企业、银行（含政策性/国有大行/股份制/城商行/农商行）、证券、基金（公募/私募）、高校、政府、机构、协会、慈善、保险、信托、期货、养老、主权基金、境外上市企业、公募 REITs、专业服务机构、司法、招投标。内置 93 套公告模板（另 6 套合同模板），完整公告类型清单见 `@references/announcement-types.md`。

**核心流程默认无需任何密钥**：本地模板生成、确定性合规审核、cninfo/opencli 公开源搜索、PDF/PaddleOCR 本地解析均无需 Key；MX 搜索（需 `MX_APIKEY`）与 GPT-4o vision（需 `OPENAI_API_KEY`）仅作为用户主动启用的可选增强。支持 Word/PDF 双格式导出、字体字号可配置、三段式预览、模板库扩充与管理。Node.js 依赖与 Noto CJK 字体均按需安装或下载，不随 Skill 内置；技能上传包只含脚本、模板与规则（165 项 / 未压缩约 1.5 MB），运行期数据目录 `library/`、`output/` 不入包。

## 版本要点

- **v1.6.0（当前版本）— DSH 原生插件**：新增 DSH 插件清单、`cordis.patch.yml`、中英文 locale、`docs/preview.svg`、`icon.svg`、市场图标和 DSH 短指南 `skill/announcement-contract-toolkit/SKILL.md`。28 个工具改由内置 stdio JSON-RPC 服务提供，默认无需安装 `mcp` 包；修复模板列表混入合同模板，工具 schema 从函数签名派生并校验参数，错误统一脱敏。在 DSH 安装 dsh-announcement-skill 并启用后，先调用 `mcp__announcement__check_environment`。
- **v1.5.1 — 技能规范合规**：能力与模板内容不变，按
  <https://open.workbuddy.cn/docs/skill> 补齐交付形态。
  - frontmatter 补 `examples_zh` / `examples_en` 各 3 条（详情页「试试这样用」），
    `description` 保持"用途 + 触发词"一句式；
  - 正文所有参考文档统一用规范要求的 `@references/` 前缀引用，11 篇全部覆盖且无死链；
  - 新增「资源约定」章节，明确 `scripts/` 调用命令/依赖、`templates/` 用途与路径；
  - 校正易过期的"74 类公告类型"表述，改为指向类型清单；
  - `build_skill_zip.py` 的形状闸扩展到 examples 数组、`@references` 覆盖、
    触发词与资源声明，并新增 `tests/test_skill_spec.py` 回归。
- **v1.5.0 — 测试套件重建 + 构建卫生**：v1.0.1/v1.0.2 时代声称的 tests/（test_v101_fixes、test_v102_fixes、validate_templates）在目录搬移中整体丢失，本轮重建为 3 个测试文件 30 项断言（版本链四源对齐、MCP 28 工具与 TOOL_DEFS 实数互查、99 套模板全量 schema/结构校验、10 份规则库校验、safe_name 路径穿越不变量、死链与钩子状态清场检查）；`build_skill_zip.py` 清场步骤新增 `.mimosa` 钩子状态目录；功能与模板内容零改动。
- **v1.4.1 — 上传包瘦身**：参考文档同主题合并（20 → 11 篇），`fonts/README.md` 并入字体文档，技能包条目 175 → 165；构建脚本每次运行默认清理 `__pycache__/*.pyc`，按文件夹上传不再被缓存文件顶过 200 项。功能与模板内容不变。
- **v1.4.0 — 生成链与审核精修**：模板正文新增 `${key:-默认值}` 缺省块，章节标题也参与变量替换，生成结果会回报缺失必填字段与残留占位符；公告与合同审核集中治理误报（串稿、百分比越界、抬头字段、法律泛指引用、责任上限口径）；`overseas-listed` 豁免法定"内幕消息"；模板库 99 套全量校验通过；MCP 工具增至 28 个（新增压缩包导入、模板学习、模板校验、库导出）。详见 `@references/changelog.md`。
- **v1.3.0 — 全量修复轮**：一次系统性代码审查修掉 45 处缺陷并逐项补最小复现回归。**不新增能力（MCP 工具数维持不变）**，模板库与审核规则库内容不变（措辞词库仅删误报条目）。要点：
  - **安全**：`--institution`、zip 条目名、模板 id 等外部输入统一经 `scripts/_paths.py` 的 `safe_name()` / `resolve_inside()` 消毒，拦截 `..` 逃逸、非法字符与 Windows 保留名（含 `CON.txt`）；MCP 错误信息脱敏后才返回远端；`export_docx` 默认写系统临时目录，不再往技能包里落二进制。
  - **合同审核收口为单一事实源**：金额/日期提取与废止法律表下沉到 `audit_contract`，`contract_risk_analysis`、`contract_diff` 改为复用；新增目录覆盖闸——每个 `rule_id` 必须登记在 `rules/contract-audit-rules.json`。
  - **公告审核误报治理**：措辞词库 102→87 条并支持词条级 severity；`logic-balance` LOG-006 改按主体分组比较；乱码检测加"必须含变音字母"闸，`mojibake_ratio` 按字符位去重。
  - **学习状态层**：读写全部原子化 + 跨进程文件锁，损坏 JSON 备份为 `.corrupt-*`；学习模板 id 改用标题+全文 SHA-256；学习模板平铺写回 `templates/` 根，学习闭环重新生效。
  - **联网源实测收敛**：`search_contract` 只保留实测可用的中国政府网政策文件库 JSON API，`association`/`court` 回退到该接口并如实标注来源，不再伪造日期与标题。
- **v1.2.0 — MCP 化接入**：新增 `scripts/mcp_server.py`（stdio，零密钥核心 + 按需优雅降级）、`pyproject.toml` 依赖分组与版本一致性闸。
- **v1.1.6 — 目录扁平化**：`assets/` 层整体上移，`templates/`、`rules/`、`presets/`、`fonts/`、`library/` 均为技能根下一级子目录。
- 更早版本（v1.1.5 及以前）的逐项记录见 `@references/changelog.md`。

## Step 0: 运行时检测

每次启动先跑环境检测，决定后续可用分支。用绝对路径调用：

```bash
# SKILL_DIR = 本技能包根目录（SKILL.md 所在目录）的绝对路径；
# 下文所有命令都用它拼接，不要依赖当前工作目录。
# 脚本内部的资源路径由 scripts/_paths.py 自行推导，无需再传。
python "$SKILL_DIR/scripts/env_check.py" 2>&1
# 或通过 setup.sh 完整安装
bash "$SKILL_DIR/setup.sh" 2>&1 | tail -50
```

`setup.sh` 会调用 `scripts/env_check.py` 输出结构化报告：Python 路径、字体、本地办公套件、本地识别引擎、公开命令行工具、本地依赖和可选增强项。**所有核心分支默认不要求任何密钥**：

| 能力 | 默认方式 | 密钥要求 |
|------|----------|---------|
| 生成/审核/管理公告 | 本地模板 + 确定性规则 + 本地数据库索引 | 不需要 |
| 公告搜索 | 巨潮资讯公开接口 → 公开命令行工具 | 不需要 |
| 文档/图片解析 | 本地文档引擎 + 本地识别引擎 | 不需要 |
| 排版文件导出 | 本地脚本与本地办公套件 | 不需要 |
| 妙想搜索扩展 | 仅已配置时启用 | 可选密钥 |
| 云端视觉识别 | 仅显式传入兜底开关时启用 | 可选密钥 |

根据报告判断：
- **生成公告 (A)**：需默认 Python + 排版生成依赖 + 本地办公套件 + 系统字体
- **搜索扩充 (B)**：默认使用免密钥的公开源；妙想搜索为可选密钥增强
- **上传解析 (C)**：需系统 Python 3.11（本地文档/识别引擎）+ 默认 Python（网络请求与解析），默认不调用云端模型
- **管理库 (D)**：仅需默认 Python

依赖缺失时按 `@references/crawler-sources.md` 的降级策略处理，不阻断对话，也不要求用户配置密钥。

## Step 1: 意图识别

根据用户输入识别 6 大分支：

| 分支 | 触发词 | 说明 |
|------|--------|------|
| **A 生成公告** | 写/生成/起草/做 + 公告/披露/通告/红头文件/年报 | 主分支，从模板库生成 |
| **B 搜索扩充** | 搜/找/查 + 公告/模板，"库里没有" | 从网上搜索公告入库 |
| **C 上传解析** | 用户给 PDF/图片/链接 | 解析用户素材入库 |
| **D 管理库** | 看/列/导出/分类 + 模板/库 | 浏览/导出/分类模板 |
| **E 批量爬取** | 爬取/批量/全部公告 + 机构/公司/代码 | 批量爬取机构全部公告，自动分类生成模板 |
| **F 压缩包批量上传** | 压缩包/批量上传/批量导入 + 公告 | 解压压缩包批量解析公告入库，可生成模板候选 |

无法判断时用 AskUserQuestion 让用户选。多意图可串行（如 B 找到后走 C 解析入库，再走 A 生成）。

## Step 2: 分支执行

### 分支 A: 生成公告

读取 `@references/dialogue-flow.md` 获取完整流程。核心 8 步：

1. **选机构类型**：从 `@references/announcement-types.md` 25 类中选（对话询问或关键词匹配）。常用：上市公司、银行、证券、公募基金、私募基金、政府、高校、国企、民企、外资、城投、互联网。基金类按公募/私募拆分为 `fund-public` 和 `fund-private` 两个目录。
2. **选公告类型**：从 `@references/announcement-types.md` 的类型清单中选，加载 `templates/<机构>-<类型>.json`（公告模板的文件名即模板 ID；合同模板统一以 `contracts-` 前缀标识，template_id 见文件内）。若模板不存在，提示走分支 B 搜索或 C 上传。
3. **对话收集信息**：按模板 JSON 的 `fields` 数组逐项确认。通用字段：公司名称、证券代码、公告日期、报告期、业绩数据、重要事项说明、联系人、签字盖章位。按模板 `fields` 顺序用 AskUserQuestion 批量或逐项询问。
4. **选风格预设**：3 套预设任选，或自定义：
   - `government-redhead`：政务红头公文（仿宋正文+黑体标题+方正小标宋红头）
   - `listed-disclosure`：上市公司规范披露（宋体+黑体）
   - `commercial-clean`：商业简洁（微软雅黑）
   - 自定义：标题/小标题/正文/表格分别配字体字号，参考 `@references/font-library.md`
5. **三段式预览**（详见 `@references/dialogue-flow.md`）：
   - (a) Markdown 结构预览：对话内展示公告骨架
   - (b) HTML 排版预览：`scripts/render_html_preview.py` 生成 HTML，浏览器打开
   - (c) 用户确认细节（字体、字号、表格列宽、图表类型）
6. **内容审核**（导出前必跑，详见 `@references/audit-rules.md`）：预览确认后先把定稿 Markdown 落盘，再跑确定性规则审核：
   ```bash
   python "$SKILL_DIR/scripts/audit_announcement.py" --input <preview.md> --template <id> --data <data.json>
   ```
   - **有错误级问题（退出码 1）**：回到第 3 步修正信息（补占位符字段、纠正日期或票数等），重新渲染后再审
   - **警告/建议级**：逐条列给用户定夺（如港股 5 位代码、标题字样），用户确认后放行
7. **导出**（两条路径，用户选）：
   - **路径 A 直接导出**（模板+数据 → 排版文件 → 便携文档）：
     ```bash
     node "$SKILL_DIR/scripts/generate_docx.js" --template <id> --data <data.json> --output <out.docx>
     python "$SKILL_DIR/scripts/convert_pdf.py" --input <out.docx> --output <out.pdf>
     ```
   - **路径 B 修改后导出**（预览 → 用户编辑 → 导出）：
     - Markdown 路径：用户编辑 .md 文件后转排版/便携文档
       ```bash
       python "$SKILL_DIR/scripts/markdown_to_docx.py" --input <edited.md> --output <out.docx> --preset <preset>
       python "$SKILL_DIR/scripts/convert_pdf.py" --input <out.docx> --output <out.pdf>
       ```
     - HTML 路径：生成可编辑 HTML（`--editable`），用户在浏览器中直接编辑文字/表格，点击"导出"按钮下载修改后的 HTML/Markdown，再转便携文档
       ```bash
       python "$SKILL_DIR/scripts/render_html_preview.py" --template <id> --data <data.json> --output <editable.html> --editable
       # 用户在浏览器编辑后下载 edited.html，然后：
       python "$SKILL_DIR/scripts/html_to_pdf.py" --input <edited.html> --output <out.pdf>
       ```
   - 双格式输出到用户指定路径，默认 `<技能根目录>/output/`。
8. **学习记录**（自动）：导出后自动记录使用日志
   ```bash
   python "$SKILL_DIR/scripts/learning_engine.py" log --template <id> --preset <preset> --fields <data.json> [--modified <mods.json>] [--font-overrides <fonts.json>]
   ```

### 分支 B: 搜索扩充库

读取 `@references/crawler-sources.md` 获取完整降级链。核心流程：

1. **关键词搜索**，按“免 Key 优先”降级链尝试（每步失败自动降级，遵守 `@references/crawler-sources.md`）：
   - (1) **巨潮资讯公开接口（默认）**：`python "$SKILL_DIR/scripts/search_announcement.py" --source cninfo --stock <代码> --category <类型>`
   - (2) **公开命令行工具**：`opencli eastmoney announcement -q "<关键词>" -f json` + `opencli web read <url>`
   - (3) **本地浏览器渲染**：用 `browser-use:control-browser` 技能，`tab.goto` + `domSnapshot()`
   - (4) **登录态抓取**：用 `kimi-webbridge` 技能，`navigate` + `save_as_pdf`
   - (5) **妙想搜索（可选增强）**：仅检测到环境变量时尝试；未配置时静默跳过，不影响核心搜索
   - (6) **反爬拦截即停**：403/验证码/WAF → 不绕，提示用户走分支 C 上传
2. **用户确认**：把公告链接/截图/解析后正文发给用户确认无误。
3. **解析入库**：走分支 C 的解析流水线。

### 分支 C: 上传解析入库

读取 `@references/ocr-pipeline.md` 获取完整解析流程。核心：

1. **类型探测**：
   - `.pdf` → 文档解析流程（系统 Python 3.11）
   - 图片 `.png/.jpg/.jpeg/.webp/.bmp/.tiff` → 图像识别流程（系统 Python 3.11）
   - 链接 `http(s)://` → 链接流程：`scripts/crawl_announcement.py`（默认 Python + 可选本地浏览器/已登录抓取）
2. **解析**（统一调用 `scripts/parse_pdf.py` 或 `scripts/ocr_image.py`）：
   ```bash
   # 系统 Python 3.11（带 fitz/paddleocr）由 scripts/_paths.py 自动探测
   # 如未自动找到，设置环境变量: export ANNOUNCEMENT_SYS_PY311=/path/to/python3.11
   python "$SKILL_DIR/scripts/parse_pdf.py" --input <file.pdf> --output <result.json>
   python "$SKILL_DIR/scripts/ocr_image.py" --input <img.png> --output <result.json>
   ```
   默认仅使用本地识别引擎，完全免密钥。只有用户明确同意云端识别并显式添加 `--gpt-fallback` 时，才检查可选密钥。
3. **结构化输出**：解析脚本输出保留原中文键（`文件名`/`正文markdown`/`元信息` 等），并新增 `标题/证券代码/发布日期/来源/原文markdown/关联URL/解析方式/置信度/表格` 顶层键。
4. **用户确认** → 首次运行 `manage_library.py` 时在本地动态创建数据库索引（`library/templates.db`，不随技能打包；按内容指纹去重）+ 存档原文到 `library/crawled/`。
5. **学习新模板**（半自动）：解析入库后提示"是否从该公告学习模板结构？"
   ```bash
   python "$SKILL_DIR/scripts/learning_engine.py" learn-template --parsed <result.json> [--institution <type>]
   ```
   提取章节/字段/机构类型，生成模板候选（status=pending），用户确认后 `apply` 入库。详见 `@references/learning.md`。

### 分支 D: 管理模板库

```bash
# 浏览
python "$SKILL_DIR/scripts/manage_library.py" list --institution <类型> --type <公告类型>
# 导出
python "$SKILL_DIR/scripts/export_library.py" [--institution <机构>] [--type <公告类型>] [--preset <预设>] --output <zip路径>
```

支持按机构类型/公告类型/风格预设/录入方式多维筛选，压缩包打包 + 表格索引表。

### 分支 E: 批量爬取机构全部公告

读取 `@references/crawler-sources.md` 获取完整流程。核心 4 阶段：

```bash
# 全流程（推荐）：指定机构 -> 双源爬取 -> 自动分类 -> 生成模板
python "$SKILL_DIR/scripts/batch_crawl_institution.py" full \
  --stock <证券代码> --max 100 --classify-by type
# 或按官网 URL
python "$SKILL_DIR/scripts/batch_crawl_institution.py" full \
  --url <公告列表URL> --institution "<机构名>" --max 50 --classify-by type
```

1. **发现**（发现）：双源查询公告列表（公开接口 + 官网爬取），URL 哈希去重
2. **爬取**（爬取）：批量下载公告文档与网页正文，限频 1 次/秒，遵守爬虫协议
3. **分类**（分类）：基于标题关键词自动分类 30+ 类型，输出 `_classification.json` 待用户确认
4. **生成模板**（生成）：每类取最优样本生成模板，存入 `library/crawled/<机构>/templates/`（运行时目录）

分类方式：`--classify-by type`（按公告类型）/ `date`（按年份）/ `topic`（按主题大类）。
用户确认分类后生成模板，模板可导入主模板库供分支 A 使用。

### 分支 F: 压缩包批量上传解析入库

读取 `@references/ocr-pipeline.md` 获取完整流程。核心命令：

```bash
python "$SKILL_DIR/scripts/batch_import_zip.py" import --zip <路径> \
  [--institution <机构名>] [--max N] [--learn-templates] [--output <报告.json>]
```

五阶段流水线：

1. **解压**：旧编码→新编码 修复中文文件名乱码，防路径穿越，跳过 `__MACOSX` 与隐藏项
2. **按类型解析**：`.pdf`→系统 Python 3.11 跑 `parse_pdf.py`；图片→`ocr_image.py`；`.docx`→内联排版解析；`.txt/.md`→直读（多编码回退）；`.html`→`crawl_announcement.extract_content()`；其余类型跳过并计入报告
3. **自动分类**：`classify_announcement` 分类 + `_infer_institution_type` 推断机构（`--institution` 可覆盖）
4. **入库去重**：`_normalize_parsed_result` + `add_crawled_record`，按内容指纹去重（重复导入只更新不新增）
5. **模板候选**（`--learn-templates`）：每类取最优样本生成模板候选到 `<批次目录>/templates/`

批次目录为 `library/crawled/<zip名>-<YYYYMMDD>/`（运行时目录），写 `_classification.json`（分类/机构/record_id/状态）。两个确认点：
- 展示 `_classification.json` 给用户确认分类与入库结果
- 模板候选经用户确认后 `python "$SKILL_DIR/scripts/manage_library.py" add --file <模板.json>` 导入主模板库，供分支 A 使用

### 分支 G: 合同管理

合同全流程管理：搜索、生成、审核、风险分析、条款对比。详见 `@references/contract-dialogue-flow.md`。

#### G.1 对话式合同生成

```bash
# 列出合同模板
python "$SKILL_DIR/scripts/chat_generate_contract.py" --list-templates
# 交互式生成合同
python "$SKILL_DIR/scripts/chat_generate_contract.py" --template <模板id>
# 从对话记录生成
python "$SKILL_DIR/scripts/chat_generate_contract.py" --conversation dialog.json --output contract.md
# 从数据文件生成
python "$SKILL_DIR/scripts/chat_generate_contract.py" --template <模板id> --data data.json --output contract.md
```

流程：选合同类型 → 收集主体信息 → 对话式条款收集 → 风险预审 → 三段式预览 → 导出 Word/PDF

#### G.2 合同搜索

```bash
# 搜索合同范本
python "$SKILL_DIR/scripts/search_contract.py" --query "采购合同"
# 按合同类型搜索
python "$SKILL_DIR/scripts/search_contract.py" --type procurement
# 指定数据源
python "$SKILL_DIR/scripts/search_contract.py" --source market --query "劳动合同"
```

数据源：本地模板库（恒参与）+ 中国政府网政策文件库（唯一实测可用的联网源；
`--source market/association/court` 均落在该接口，association/court 回退时在 stderr
说明原因，结果的 source 字段如实标注出处，绝不伪造日期）。

#### G.3 合同审核

```bash
# 审核合同
python "$SKILL_DIR/scripts/audit_contract.py" --input <合同文件>
# 指定模板
python "$SKILL_DIR/scripts/audit_contract.py" --input contract.md --template <模板id>
# 使用本地 LLM 语义复核
python "$SKILL_DIR/scripts/audit_contract.py" --input contract.md --llm local --semantic-brief brief.md
# 输出报告
python "$SKILL_DIR/scripts/audit_contract.py" --input contract.md --output report.json
```

10 组审核规则：条款完整、主体信息、金额财务、日期期限、违约责任、风险条款、法律引用、措辞规范、格式规范、自定义

#### G.4 合同风险分析

```bash
# 六维风险分析
python "$SKILL_DIR/scripts/contract_risk_analysis.py" --input <合同文件>
# 输出报告
python "$SKILL_DIR/scripts/contract_risk_analysis.py" --input contract.md --output risk_report.json
```

风险维度：条款缺失、权利义务失衡、法律合规、财务、履约、争议

#### G.5 合同条款对比

```bash
# 对比两份合同
python "$SKILL_DIR/scripts/contract_diff.py" --file1 contract1.md --file2 contract2.md
# 输出对比报告
python "$SKILL_DIR/scripts/contract_diff.py" --file1 contract1.md --file2 contract2.md --output diff_report.json
```

#### G.6 合同 Word 生成

```bash
# 生成合同 Word 文档
node "$SKILL_DIR/scripts/generate_contract_docx.js" --template <模板id> --data <data.json> --output <output.docx>
```

合同专用排版：A4 纵向，页边距 3cm，条款自动编号，签署栏专用格式

## Step 3: 结构化输出

每次任务结束输出编号段落报告：
1. **任务类型**：生成/搜索/解析/管理/批量爬取/批量上传
2. **使用模板**：模板编号或"自定义"
3. **生成文件**：路径列表（排版文件/便携文档/结构化数据）
4. **入库记录**：记录编号、解析方式、置信度
5. **环境状态**：本次用到的 Python 解释器与工具，缺失项
6. **审核结果**：错误/警告/建议统计（生成分支走内容审核后必填）
7. **下一步建议**：如"模板库已扩充，建议补充 XX 字段"

## 关键约束

- 脚本路径统一通过 `scripts/_paths.py` 的 `SKILL_DIR` 推导，禁止硬编码绝对路径。
- Windows 中文路径加引号；shell 传中文给 `kimi-webbridge` 用临时文件 + `curl.exe --data-binary`。
- 本地识别引擎首次模型下载较慢，setup.sh 静默触发预下载。
- 通用识别引擎无中文语言包，中文统一用本地识别引擎，仅英文兜底。
- 预览 HTML 用 `start preview.html`（Windows）打开浏览器。
- 遵守爬虫协议，遇反爬拦截即停，引导用户上传 PDF 或用已登录浏览器。
- 模板 JSON Schema 详见 `templates/_schema.json`。
- 用户缺字体时用 `scripts/install_fonts.py` 处理：`--download` 下载开源字体（Noto Sans SC / Noto Serif SC）、`--install` 用户级安装（免管理员），不要用管理员权限装系统字体。
- 内容审核与合规规则遵循 `rules/audit-rules.json`（开关）、`sensitive-words.json`（敏感词）、`wording-rules.json`（措辞）、`irrelevance-rules.json`（无关内容）、`logic-balance.json`（数据勾稽 LOG-006）与 `custom-rules.json`（用户自定义），按机构类型加载对应词组（参见 `@references/audit-rules.md`）。
- 用户自定义审核规则用 `scripts/manage_audit_rules.py` 增删查改，规则引擎覆盖不到的语义问题用 `--semantic-brief` 交 Claude 复核（参见 `@references/custom-audit-rules.md` 与 `@references/custom-audit-rules.md`）。

## 自主学习进化

本技能具备自主学习能力，从使用过程中不断优化。详见 `@references/learning.md`。

- **使用习惯记录**：每次生成公告后自动记录使用日志
- **偏好画像**：分析日志，生成用户偏好（常用模板/字段默认值/字体偏好）
- **模板学习**：解析分支解析公告后从公告结构提取新模板候选
- **优化建议**：生成模板字段优化建议 + 个性化风格预设
- **查看/应用建议**：查看建议列表 / 应用指定建议

定期（如每 10 次使用后）运行分析与建议让技能持续进化。

## 渐进披露

本技能内容庞大，按需读取参考文档：
- 选机构/公告类型时读 `@references/announcement-types.md`（25 类机构 + 完整公告类型清单 + 模板索引）
- 配字体、字号与风格预设时读 `@references/font-library.md`
- 生成排版、导出 DOCX/PDF 时读 `@references/dialogue-flow.md`
- 搜索公告、批量爬取与合规边界时读 `@references/crawler-sources.md`
- 解析文档/图片、压缩包批量导入时读 `@references/ocr-pipeline.md`
- 合同类型选择与合同对话流程时读 `@references/contract-dialogue-flow.md`
- 合同审核规则与风险防范时读 `@references/contract-audit-rules.md`
- 内容审核与合规规则时读 `@references/audit-rules.md`
- 自定义审核规则与语义复核时读 `@references/custom-audit-rules.md`
- 查历史版本改动时读 `@references/changelog.md`
- 学习进化时读 `@references/learning.md`

## MCP Server 接入（v1.2.0 起）

本技能自带 stdio MCP Server（`scripts/mcp_server.py`），把 28 个能力封装为标准 MCP 工具，供支持 Model Context Protocol 的 agent 直接调用。

启动与自检：

```bash
python "$SKILL_DIR/scripts/mcp_server.py" check    # 自检：工具数/工具名/模块可导入性/mcp 是否可用（不依赖 mcp 包）
python "$SKILL_DIR/scripts/mcp_server.py"          # 以 stdio 协议启动 MCP Server
```

在 MCP 客户端配置中登记（命令按本机 Python 路径调整）：

```json
{
  "mcpServers": {
    "announcement-skill": {
      "command": "python",
      "args": ["<SKILL_DIR>/scripts/mcp_server.py"]
    }
  }
}
```

工具清单（28 个）：

| 能力域 | 工具 |
|--------|------|
| 生成 | `list_announcement_templates` · `list_contract_templates` · `generate_announcement` · `generate_contract` · `preview_announcement_markdown` · `preview_announcement_html` · `export_docx` |
| 搜索/抓取 | `search_announcement` · `search_contract` · `crawl_announcement_page` · `classify_announcement` |
| 解析/OCR | `parse_pdf_document` · `ocr_image_document` · `convert_to_pdf` |
| 审核/风险 | `audit_announcement` · `audit_contract_document` · `audit_document_format` · `analyze_contract_risk` · `compare_contracts` |
| 规则/库/字体 | `list_custom_rules` · `library_statistics` · `import_zip_archive` · `learn_template` · `validate_templates` · `export_library` · `resolve_font` · `list_style_presets` |
| 环境 | `check_environment` |

约定：

- **零密钥核心工具**（模板列表/生成/预览/公告与合同审核/风险分析/条款对比/分类/自定义规则/库统计/压缩包导入/模板学习与校验/库导出/字体/预设/环境自检）只依赖标准库或已装的 python-docx，可直接用。
- **按需能力**（搜索/抓取需 `requests`(+`bs4`,`lxml`)，PDF/OCR 需 `PyMuPDF`/`pdfplumber`/`paddleocr`，HTML→PDF 需 `playwright` 或 LibreOffice，MX 搜索需 `MX_APIKEY`）在依赖缺失时返回 `{"error","hint","ok":false}` 优雅降级，不影响其它工具。
- 复杂入参用 JSON 字符串传入（如 `data_json`），返回均为可序列化结构。审核类工具默认走离线确定性规则引擎（`offline=true`）。

## 资源约定（技能包目录）

按官方技能包结构，本技能的根目录只有 `SKILL.md` 与三个可选资源目录；
开发期脚本（`build_skill_zip.py`、`tests/`、`pytest.ini`、`package.json` 等）
**不随技能包上传**。

- 参考文档以 `@references/announcement-types.md` 这类路径按需读取，共 11 篇，
  全部在「渐进披露」列出；引用必须写全到具体文件名，不得指向不存在的文档。
- `scripts/` — 由 Bash 工具执行的脚本，入口与参数已在 Step 0 与分支 A–G 逐条声明：
  `scripts/env_check.py`（环境检测，无参数）、
  `scripts/chat_generate.py --template <ID> --data <JSON> --output <MD>`（生成）、
  `scripts/audit_announcement.py --input <MD> --template <ID>`（审核）、
  `scripts/chat_generate_contract.py --list-templates`（合同模板）、
  `scripts/mcp_server.py check | （无参数启动 stdio）`（MCP 自检/启动）。
  运行环境：核心生成与审核用默认 Python（≥3.8，标准库）；搜索抓取需
  `requests`/`beautifulsoup4`/`lxml`，Word/Excel 需 `python-docx`/`openpyxl`；
  PDF/OCR/HTML→PDF 需 `PyMuPDF`/`pdfplumber`/`paddleocr`/`playwright`，建议系统 Python 3.11；
  Node 导出链路需 `npm install`（`docx`/`image-size`）。分层安装见 `requirements.txt`
  与 `setup.sh`，依赖缺失时按 `@references/crawler-sources.md`、
  `@references/ocr-pipeline.md` 的降级策略执行。
- `templates/` — 99 份公告/合同模板 JSON（文件名即模板 ID；`_schema.json`、
  `_contracts-schema.json` 是结构约束，不是模板），生成时按
  `templates/<机构>-<类型>.json` 或 `templates/contracts-<类型>.json` 读取，
  结构契约见 `@references/announcement-types.md`；不得把用户聊天记录或导出成品写入该目录。
- `presets/` 3 套排版预设、`fonts/` 字体注册表属于 `templates/` 的配套资源，
  读取方式见 `@references/font-library.md`。
