# announcement-skill 更新日志

SKILL.md 只保留最近一版要点，完整历史记录在此。两点阅读约定：文中出现的路径为当时结构，现役路径以 SKILL.md 正文与 `scripts/` 代码为准；文中提到的 `tests/` 及其文件名属于开发仓库产物，**不随本技能包分发**，发布前的形状断言与端到端自证由开发侧构建脚本把守。

## v1.6.0 更新日志（2026-12-18）

本轮把 announcement-skill 改造成可上架 dsh-market 的 DeepSeek Harness 原生插件，并把 stdio MCP 服务改为零第三方依赖的内置实现。

- **DSH bundle**：`package.json` 增加 `dsh.bundle.patch`、`engines.dsh` 与打包白名单；新增 `cordis.patch.yml`，动态从已安装包解析路径，挂载 `@deepseek-ai/dsh-mcp-client`（serverName `announcement`）和 `@deepseek-ai/dsh-skill-filesystem` 的短指南。
- **中英文元数据与配图**：新增 `locale/zh.json`、`locale/en.json`（能力、依赖、联网/外传边界、停用影响与法律提示）、`docs/DETAIL.md`、`docs/DETAIL.zh.md`、`docs/preview.svg`、`icon.svg` 与 `assets/store-icon.png`。
- **内置 stdio JSON-RPC 服务**：`scripts/mcp_server.py` 默认无需 `mcp` 包即可提供 initialize、tools/list、tools/call 等 28 个工具；支持 2025-06-18、2025-03-26、2024-11-05 协议回退，`--sdk` 保留旧 SDK 兼容路径。
- **工具契约与错误边界**：`tools/list` 的 inputSchema 从函数签名派生；校验未知参数、必填项与标量类型（布尔值不当作整数）；工具异常统一返回脱敏的错误与 `isError`。
- **缺陷修复**：公告模板列表不再混入 `contracts-*.json` 合同模板。
- **环境自检真实化**：`check_environment` 报告真实 Python 版本、当前解释器的依赖 import 探测与逐项 `capabilities`（含 `missing` 与限制说明）；`ok:true` 只表示基础运行时可用，不再暗示可选依赖已就绪。
- **可编辑 HTML 预览**：编辑工具栏改为 sticky，滚动后不再盖住正文；含换行的字段型段落取消首行缩进，普通叙述段落保持原缩进。
- **DSH 指南与 README**：新增 `skill/announcement-contract-toolkit/SKILL.md`，引导先检查环境，再按模板→补全→预览→导出工作；说明联网搜索、云端 OCR 的边界。README 改为完整双语说明。
- **测试**：新增 `tests/test_dsh_bundle.py` 回归，检查插件清单、locale、详情图、技能 bundle 与打包白名单；版本链同步到 1.6.0。

## v1.5.1 更新日志（2026-11-29）

本轮只做**技能规范合规**，功能、模板与规则内容零改动（依据 <https://open.workbuddy.cn/docs/skill>）：

- **frontmatter 补全**：新增 `examples_zh` / `examples_en` 各 3 条（详情页「试试这样用」），
  `author` 改为带引号字符串；8 项必填保持单行明文，`description` 仍是"用途 + 触发词"一句式。
- **参考引用规范化**：正文 31 处 `references/xxx.md` 全量改为规范要求的
  `@references/xxx.md`；11 篇参考文档在「渐进披露」全部列出，无死链、无孤儿。
- **资源约定章节**：明确 `scripts/` 的调用命令与参数、运行环境与分层依赖，
  `templates/` 的数量、命名契约与用途，`presets/` 与 `fonts/` 的配套关系。
- **文案校正**：移除无法反查的"74 类公告类型"表述，改为指向
  `@references/announcement-types.md` 的完整清单（93 公告 + 6 合同模板、25 类机构实测不变）。
- **闸与回归**：`build_skill_zip.py` 的朴素解析器支持 `examples_zh/en` 数组，
  新增 examples 数组、`@references` 覆盖、触发词与资源声明检查；
  新增 `tests/test_skill_spec.py` 回归（开发期文件，不随技能包分发）。

## v1.5.0 更新日志（2026-11-08）

本轮只做**质量完善**，功能、模板与规则内容零改动。

- **🧪 测试套件重建（0 → 30 项）**：v1.0.1/v1.0.2 曾建的 `tests/test_v101_fixes.py`、`tests/test_v102_fixes.py` 与 `tests/validate_templates.py` 在目录搬移中整体丢失（changelog 仍在声称其存在）——本轮重建为 `tests/test_version_consistency.py`（版本链四源对齐、MCP 28 工具与 TOOL_DEFS 实数互查、safe_name 路径穿越不变量、死链与 .mimosa 清场检查）、`tests/test_templates.py`（99 套 = 93 公告 + 6 合同全量校验：schema 必填字段、structure.sections heading/body、fields 列表形态、clauses dict 形态）、`tests/test_rules.py`（10 份规则库解析与引用存在性）；另建 `pytest.ini`（testpaths=tests + no:cacheprovider）。测试仍属开发仓库产物，不随技能包分发。
- **🧹 构建卫生**：`build_skill_zip.py` 的 `clean_source()` 新增清理 `.mimosa`（ZCode 安全钩子会话状态，每会话再生；JSON+.source 文件按文件夹上传会被平台拒收）。
- **核对确认**：25 类机构 = 模板前缀族实测 25；99 套模板 = 93 公告 + 6 合同；MCP 工具实测 28 与文档一致；md 相对链接零死链。

## v1.4.1 更新日志（2026-11-06）

本轮只做**上传包瘦身**，功能与模板内容不变。

- **📚 参考文档合并（20 → 11 篇）**：同主题文档并为一份，原有交叉引用全部改指新位置：
  - `crawler-sources.md` ← compliance / batch-crawl（公告源 + 批量爬取 + 合规）
  - `custom-audit-rules.md` ← semantic-audit（自定义规则 + 六维语义复核）
  - `contract-audit-rules.md` ← contract-risk-guide
  - `contract-dialogue-flow.md` ← contract-types
  - `font-library.md` ← style-presets（字体 + 字号 + 风格预设）
  - `ocr-pipeline.md` ← zip-import
  - `dialogue-flow.md` ← docx-generation
  - `announcement-types.md` ← institution-categories
- **🧹 冗余文件**：`fonts/README.md` 的按需下载说明并入 `font-library.md`；`fonts/` 只保留 `font-registry.json`。
- **📦 上传包**：条目数 175 → 165，压缩后约 549KB；构建脚本每次运行都先清 `__pycache__/*.pyc`，避免按文件夹上传时被缓存文件顶过 200 项。

## v1.4.0 更新日志（2026-11-06）

本轮聚焦**生成链可用性、审核误报治理与工具面补全**。模板库扩到 99 套（93 套公告 + 6 套合同），全部通过结构校验；MCP 工具从 24 个增至 28 个。

- **🧩 生成链**：
  - 模板正文新增 `${key:-默认值}` 缺省块，与已有的 `${key}`、`${key:+内容}` 并存；`chat_generate`、两个预览器、两个 docx 生成器的替换顺序统一为"缺省块 → 条件块 → 普通变量"，默认值里可以再嵌变量。
  - 章节标题也走变量替换，标题中的 `${...}` 不再原样输出。
  - 新增 `chat_generate.validate_data()` / `find_unfilled_placeholders()`：CLI 生成后把缺失必填字段与残留占位符打到 stderr，MCP `generate_announcement` 在返回值里同时给出 `missing_fields` / `unfilled_placeholders`，`ok` 随之为 false。
- **📋 公告审核（误报治理）**：
  - REL-003 先剥离 `<div align=...>` 版式标签再比对；REL-004 改用强机构名正则 + 噪声词清理 + 关联方白名单，普通"本公司/管理人"不再被判串稿。
  - LOG-005 跳过增长率、阈值类百分比句（"增长 120%""不低于 30%"不是区间越界）。
  - WORD-010 跳过标题行与"公司简称：/基金名称：/报告期："等抬头字段；WORD-011 把"本规定/该办法/相关协议"等泛指引用排除在法律书名号检查外。
  - FMT-003 标题格式只对公文文种词生效；`overseas-listed` 机构条目新增 `豁免敏感词`，法定"内幕消息"不再触发 SEC-001。
- **⚖️ 合同审核**：责任上限只认"赔偿/责任"口径，只限"违约金总额"不再被当成责任上限而放过 RISK-001（有上限时降为提示并说明）；WORD-C10 在"免费维修/免费更换/免费保修"等售后语境下不再误报。
- **🗂️ 模板库**：修正 99 套模板中的字段名笔误与正文缺陷（如 `issuation_object`、法定代表人变更句式、发行市盈率、股东大会出席数据），清理 82 个模板文件里中英文之间的多余单空格，避免 WORD-010 与排版噪声。
- **🛠️ 库管理**：`manage_templates validate/import` 按模板类型路由公告/合同两套 Schema（合同另校验 `clauses.signatures`）；`export_library` 在索引缺失时自动建库扫描，Excel 导出失败返回非零退出码。
- **🔤 字体**：`font_registry.load_registry()` 校验快照平台，换机器/换系统自动重扫（随包分发的注册表不再把别人机器的字体当成本机可用）；回退链外的未知字体先查系统字体再回落，不把不存在的字体名写进 docx。
- **🔌 MCP 工具（24 → 28）**：新增 `import_zip_archive`（压缩包批量导入）、`learn_template`（从解析结果学习模板）、`validate_templates`（模板结构校验）、`export_library`（模板库导出 ZIP/Excel）；全部走 `_silent()` 委托，stdout 只留 JSON-RPC。

## v1.3.0 更新日志（2026-10-14）

本版本为**全量修复轮**：对生成链、安全、合同/公告两个审核引擎、学习状态层与联网搜索做了一次系统性代码审查，45 处缺陷全部修复并逐项补充最小复现回归测试。**不新增能力：MCP 工具数维持 24 个**，模板库与审核规则库内容不变（措辞词库仅删除误报条目）。

- **🛡️ 安全加固**：
  - 新增 `_paths.safe_name()` / `resolve_inside()`：`--institution`、zip 条目名、模板 id 等外部输入在拼进路径前统一压成安全片段——`..` 逃逸、`:` `*` 等非法字符、Windows 保留名（含 `CON.txt` 这类带扩展名的设备名）一律拦截或改名；`batch_import_zip` 解压同时保留 zip-slip 检查。
  - `search_announcement.search_mxsearch`：`MX_SEARCH_SCRIPT` 必须是绝对路径且后缀为 `.py`，否则拒绝执行——宿主工作目录由外部决定，相对路径等于执行"当前目录下恰好叫这个名字的任意脚本"。
  - `mcp_server` 错误信息经 `_redact()` 脱敏（本机家目录与技能包路径替换为占位符）再返回远端；`export_docx` 默认输出改到系统临时目录（不再往技能包里写二进制 `.docx`），文件名用内容 SHA-1 摘要（`hash(md)` 随 `PYTHONHASHSEED` 变化，无法幂等）。
  - `crawl_announcement` robots.txt 判定重写：按 User-agent 分组解析（此前给 baiduspider 写的 Disallow 会把本工具一起拦掉），最长 Allow 前缀优先放行；cninfo 接口全面升级 https。
- **🔗 生成链完整性**：
  - `chat_generate_contract` 的 `date_range` 字段提取返回 `"起 至 止"` 可渲染字符串，不再把元组 `('2024-01-01', '2024-12-31')` 插值进合同正文。
  - `manage_templates` 模板列表的章节统计改读 `structure.sections`（此前读顶层 `sections`，所有模板恒显示 0）；模板校验同步区分两级字段。
  - `render_html_preview` 表格单元格修复双重 HTML 转义（`A&B` → `A&amp;amp;B`）。
  - `crawl_announcement` searchkey 模式仅在传入 6 位证券代码时按 `secCode` 过滤（传公司名时"代码==名称"导致结果恒为空）。
  - 全部脚本的 Windows `stdout.reconfigure` 加防御：宿主接管输出流时 import 期不再抛错。
- **⚖️ 合同审核引擎（`audit_contract` 收口为唯一事实源）**：
  - 金额/日期提取、废止法律表（长名优先、单次命中只报一次）下沉到 `audit_contract`，`contract_risk_analysis` 与 `contract_diff` 改为复用——此前三个文件各养一套正则，"民法典出现在正文别处"会被当成白名单放过过时的《合同法》引用。
  - `contract_risk_analysis` 单方违约判定改为"违约与甲/乙方同句同现"（旧逻辑全文有"甲方"和"违约"即成立，任何合同都误判）；同义模式命中去重，不再把风险分推高一档；质保期限、适用法律等正则收紧。
  - `contract_diff.load_file` 支持 docx/pdf（与审核引擎共用读取器，旧版会把 docx 当文本读）；读取失败抛 `ValueError` 而非 `sys.exit(2)`——后者在 MCP 宿主里会直接打死 stdio 服务。**全库约定：库代码只抛异常，退出码留给 CLI 入口。**
  - 新增目录覆盖闸：`audit_contract` 发出的每个 `rule_id` 必须登记在 `rules/contract-audit-rules.json`，防"代码报了、目录没名字"。
- **📋 公告审核引擎（误报治理）**：
  - 自定义规则执行统一收敛到共享引擎 `custom_rules.evaluate_rules`（删除 `audit_announcement` 内 162 行重复实现），机构/模板白名单无法判定时显式说明而不是静默失效。
  - `rules/wording-rules.json`：删除 15 条与正常词组同形的词条（"基金客户/参与期货/其成本"等，102→87 条），并支持**词条级 severity**——『其它』降为警告、『书写』『凑巧』降为建议，风格类词条不再把整份文档判成不通过。
  - `rules/logic-balance.json` LOG-006 重构：命名组（数值/单位/主体）+ 按主体分组比较——"A 公司持股 60%、B 公司 40%"不再误报；派息按口径拆成"每10股派息/每股派息"两个指标；募集资金拆分"总额/净额"；新增募集资金净额指标。subject 启发式只会漏报、不会误报。
  - `text_quality` 乱码检测：Latin 系误码特征放宽到 C1 控制区/CP1252 高位标点，同时加"必须含变音字母"闸——中文正文的 `……——""` 连串标点、™®©、正常法语变音符不再误报；`detect_mojibake` 记录片段真实起止（旧版截断到 60 字符），`mojibake_ratio` 按字符位去重统计——整篇乱码的 PDF 乱码率从永远过不了阈值（约 0.68）修正为 ≈1.0。
- **💾 学习状态层**：
  - `learning_engine` 读写全部原子化（临时文件 + `os.replace`），损坏 JSON 降级为默认值并备份 `.corrupt-*`——此前半截 `learning_log.json` 会让每条学习命令永久抛异常；`learning_log` / `template_suggestions` 的读-改-写加跨进程文件锁（MCP server 与 CLI 并发写时后写整份覆盖前写）。
  - 学习模板 id 从 `md5(标题+正文前500字)` 改为全文 SHA-256：开头相同、后文不同的两篇公告不再撞 id 互相覆盖；同一公告重复学习不再堆重复建议。
  - `cmd_apply` 按模板库 v1.7 扁平约定平铺写入 `templates/` 根目录（旧版写进 `templates/<机构>/` 子目录，`scan_all_templates` 扫不到，学习闭环名存实亡），并拒绝覆盖非学习模板；`manage_library.scan_all_templates` 改 rglob 兼容历史子目录数据。
  - `parse_pdf` 的 fitz 文档句柄与 300dpi 临时图目录改由 `finally` 统一释放——解析中途抛错时 Windows 会一直锁住源 PDF、临时目录永不清理。
- **🌐 联网源实测收敛（`search_contract`）**：
  - 对旧实现的三个联网源逐一实测：`so.samr.gov.cn`/`htsg.samr.gov.cn` DNS 不解析；裁判文书网列表由 JS 会话渲染直连拿不到；pkulaw 返回 500、isc.org.cn 404。且旧实现把 `date` 写成 `datetime.now()`（伪造日期）、从 HTML `<a>` 标签猜标题。现改为唯一实测可用接口——**中国政府网政策文件库 JSON API**（国务院文件 + 部门文件两个 tab），真实发布日期、真实文号与发布机关；`association`/`court` 回退到该接口并在 stderr 说明原因，结果 `source` 字段如实标注；`auto` 模式合并为一次检索（三个名义源本就是同一接口）；未知 `--source` 显式报错。
- **📦 依赖与元数据**：
  - `requirements.txt` 重写：删除不存在的 `pip --only-level2` 开关（pip 没有这个参数），三层依赖逐层给出可复制命令，补 MCP Server 运行时（`mcp>=1.0.0`，与 pyproject 的 `mcp` 分组对齐——此前照 requirements 装环境跑不起 MCP Server）、playwright 浏览器内核下载步骤；幽灵引用 `setup_guide.md` 改为 `references/ocr-pipeline.md`。
  - 版本一致性测试扩为**六处**（新增 `requirements.txt` 头部），并新增依赖分组一致性闸：requirements 第 1/2 层必须与 pyproject `core`/`parse` 完全一致。
- **🧪 测试**：新增 `tests/test_bugfix_v130.py`（35 个最小复现，覆盖上述 A 安全/B 生成链/C 合同引擎/D 公告引擎/E 状态层五域）；`test_bugfix_v115.py` 的法院源用例改写为政策文件库 JSON 契约（旧用例 mock 的 HTML 抓取层已整体废弃）。全套 **340 通过 2 跳过**（305 → 340）。



## v1.2.0 更新日志（MCP Server 接入）

本版本聚焦 **MCP 化接入**与**打包元数据对齐**，把已有脚本能力以标准 MCP 工具形式对外暴露，并补齐 Python 打包与版本一致性。

- **🔌 新增 MCP Server（`scripts/mcp_server.py`，stdio 协议，24 个工具）**：把公告/合同的生成·搜索·解析·审核·对比·库管理封装为可被任意支持 Model Context Protocol 的 agent 直接调用的工具。六大能力域全覆盖：
  - 生成（7）：`list_announcement_templates`、`list_contract_templates`、`generate_announcement`、`generate_contract`、`preview_announcement_markdown`、`preview_announcement_html`、`export_docx`
  - 搜索/抓取（4）：`search_announcement`（auto/cninfo/opencli/mxsearch）、`search_contract`（auto/market/association/court/local）、`crawl_announcement_page`、`classify_announcement`
  - 解析/OCR（3）：`parse_pdf_document`、`ocr_image_document`、`convert_to_pdf`
  - 审核/风险（5）：`audit_announcement`、`audit_contract_document`、`audit_document_format`、`analyze_contract_risk`、`compare_contracts`
  - 规则/库/字体（4）：`list_custom_rules`、`library_statistics`、`resolve_font`、`list_style_presets`
  - 环境（1）：`check_environment`
- **设计**：核心工具零密钥、零重依赖（模板生成/规则引擎/本地源检索/合同风险与对比/字体解析/库统计/环境自检）；需要 requests/bs4/PyMuPDF/paddleocr/python-docx/playwright 或 API Key 的能力按需优雅降级——懒加载 + try/except 返回结构化 `{"error","hint"}`，绝不崩溃、绝不阻塞其余工具。底层审核/抓取脚本大量 `print`，全部委托调用统一用 `_silent()` 捕获 stdout/stderr，保护 stdio JSON-RPC 通道。审核类工具把写文件的 `main()`/退出码接口转成返回 JSON 载荷的结构化工具。
- **📦 打包与元数据对齐**：新增 `pyproject.toml`（PEP 621 元数据 + `core`/`parse`/`mcp` 可选依赖分组，脚本型技能不打包 python module）；`package.json` 补 `name/version/description`；修正 `requirements.txt` 头部版本漂移（v1.0.6 → v1.2.0）。版本一致性由 `tests/test_version_consistency.py` 强制：SKILL.md frontmatter/metadata、package.json、pyproject.toml、`mcp_server.VERSION` 五处必须同版本。
- **🐛 主动代码审查修复 4 类真实缺陷**（均已用最小复现确认）：
  - `audit_contract.check_amt` 金额大小写用"阿拉伯×大写"笛卡尔积逐一比对，合同有 ≥2 个金额时必然自相矛盾误报错误——改为"每个大写金额须匹配到某个阿拉伯金额，否则报不一致"，消除保证性误报同时保留真实不一致告警。
  - `audit_contract.check_word_c` 把"定金→订金"当错别字提示——`定金`（担保定金，适用定金罚则）与 `订金`（预付款）是两个不同法律概念，误报会诱导用户引入法律错误；删除该条目。
  - `chat_generate._render_template` 条件块正则 `\$\{(\w+):+\+([^}]*)\}` 无法跨越内层 `${var}`，`${company:+${company}（盖章）}` 输出残缺（与 `render_markdown_preview` 不一致）——正则改为支持一层嵌套 `(?:[^{}]|\$\{[^{}]*\})*`。
  - `audit_contract.check_law` 与 `contract_risk_analysis.analyze_legal_compliance` 法律名子串三重命中：《涉外经济合同法》同时命中"合同法/经济合同法/涉外经济合同法"报三次——按长度降序并消费命中子串，单条引用只报一次。
- **🧪 测试**：新增 `tests/test_v120_mcp_server.py`（工具注册与计数、schema 派生、stdout 静默、零依赖核心工具端到端、needs-deps 优雅降级、self_check）、`tests/test_version_consistency.py`（五处版本一致）、`tests/test_bugfix_v120.py`（4 类缺陷修复路径回归）。全套 **307 通过 1 跳过**（279 → 307）。

## v1.1.6 更新日志（2026-09-04）

- **📦 目录扁平化（上传两级合规）**：`assets/` 层整体上移，模板库 `templates/`、审核规则 `rules/`、风格预设 `presets/`、字体 `fonts/`、学习库 `library/` 现为技能包根目录下的一级子目录。合同模板由 `contracts/<类型>/` 子目录平铺为 `templates/contracts-<类型>-<名>.json`（template_id 不变）；`find_template` 快路径改为 templates/ 根文件名直查；`manage_library scan_all_templates` 在模板 JSON 缺 institution_type 时从文件名前缀推导（`contracts-` 前缀 → contracts）；合同四脚本（audit_contract / chat_generate_contract / contract_risk_analysis / search_contract）扫描范围收窄至 `contracts-*.json`；`generate_docx.js` / `generate_contract_docx.js` 同步适配扁平结构。
- 本文件 v1.1.5 及更早日志中的 `assets/...` 路径为历史记录，现役路径一律不含 `assets/` 前缀。

## v1.1.5 更新日志（2026-08-25）

本版本聚焦**合同对比正确性与模板库完整性**，主动代码审查新发现并修复 5 类真实缺陷。

- **🐛 修复 contract_diff 编号式条款键错位**：`extract_clauses` 三套独立正则串行跑，编号式条款（"1. 标题"/"一、标题"）把编号组当标题、真实标题被吞入正文，跨文件对比键全部退化为序号（"1"/"2"/"一"），导致差异报告张冠李戴；且模式间互相覆盖/吞行。现重构为标记定位 + 切片：先找全部条款标记（第X条/数字/中文编号），相邻标记之间即条款正文，同名条款先到先得防覆盖；正文中 "100.5万元" 不再误当新标记截断条款。
- **🐛 修复 scan_all_templates 漏索引合同模板**：`manage_library.py` 用非递归 `glob("*.json")` 扫描，而合同模板位于 `assets/templates/contracts/<类型>/` 子目录，6 个合同模板全部未被索引，分支 D 浏览/统计/导出永远看不到合同模板。现改用 `rglob` 递归扫描，索引模板 93 → 99，`_` 开头的 Schema 文件统一跳过。
- **🐛 修复 search_court 法院源恒返空**：原实现只取 `COURT_SOURCES[:1]`，而首个源（裁判文书网）只有 `api_url` 没有 `search_url`，url 为空被 continue，`--source court` 任何查询都返回空列表。现遍历全部源并跳过无 `search_url` 的源，北大法宝等可用源正常产出结果。
- **🐛 修复空查询备选模板列表恒空**：搜索无结果时 `search_contract.py` 调 `search_local_templates("")` 列出可用合同模板作备选，但空查询时 `match_score` 恒为 0 返回空列表，备选提示形同虚设。现无查询词时列出全部本地合同模板。
- **🐛 修复 learn-template 章节正文丢换行**：`learning_engine.cmd_learn_template` 章节 body 拼接首行不带换行符，第二行直接粘连到第一行末尾（"第一行第二行"），学习出的模板结构失真。现行与行之间补换行符。
- **✅ 新增 14 个回归测试**：`tests/test_bugfix_v115.py` 涵盖 5 类 bug 全部修复路径（编号/中文编号/第X条三种条款格式、递归扫描计数、fake 网络层验证法院源路由、空查询备选、章节拼接）。全套 **279 通过 1 跳过**（265 → 279）。

## v1.1.4 更新日志（2026-08-18）

本版本聚焦**字段提取正确性与审核误报治理**，主动代码审查新发现并修复 3 类真实缺陷 + 2 处文档乱码。

- **🐛 修复 extract_company_name 公司名带前导垃圾**：`chat_generate.py`/`chat_generate_contract.py` 的公司名正则因 `re.search` 从最早汉字起贪婪吞入前导文字，`甲方是华夏基金管理有限公司` 会整体返回、污染 `company_name` 模板字段。现新增 `_COMPANY_LEAD_NOISE` 剥离左侧高置信度语境词（甲方/乙方/是/为/由…），同时把字符类上界 U+FFFD 修正为 U+9FFF 与 contract 版对齐；字号含虚词（如“华是科技”）不被误伤。
- **🐛 修复 analyze_financial_risk 违约金比例全文误报**：原实现把全文任意百分比当违约金比例，`预付款40%` 被误报为“违约金比例40%过高”。现收窄到“违约金/滞纳金”语境匹配，真实高违约金仍可命中。
- **🐛 修复 analyze_legal_compliance 利率全文误报**：原实现把全文任意百分比当利率，`合格率100%` 被误报为“利率100%超过法定上限”。现收窄到“利率/利息/年化/月息/日息/年息”语境匹配，真实高利率仍可命中。
- **📚 清理 2 处 U+FFFD 乱码**：`audit_contract.py` 文档字符串（应为“叁仟万元”）与本日志 v1.1.2 条目的修复 emoji。
- **✅ 新增 23 个回归测试**：`tests/test_bugfix_v114.py` 涵盖 3 类 bug 全部修复路径 + 风险结构完整性验证。全套 **265 通过 1 跳过**（242 → 265）。

## v1.1.3 更新日志（2026-08-10）

本版本聚焦**字段提取准确性与审核描述修正**，新发现并修复 4 类真实缺陷。

- **🐛 修复 chat_generate_contract 短公司名识别失败**：`_COMPANY_RE` 正则使用 `{2,30}?` 要求公司名前缀至少 3 个汉字，导致 `某某有限公司`、`某某集团` 等 2 字简称全部漏识别。`chat_generate.py` 在 v1.1.2 已修复为 `{0,30}?`，但 `chat_generate_contract.py` 未同步。改为 `{0,30}?` 后短简称正常命中。
- **🐛 修复 contract_risk_analysis 失衡描述文案错误**：`analyze_imbalance` 的模式 `"甲方承担一切责任"` 描述写成 `"单方面免除甲方责任"`，但"承担一切责任"是加重责任不是免除，是从上方 `"甲方不承担"` 条目复制粘贴时的错误。改为 `"单方面加重甲方责任"`。
- **🐛 修复布尔字段提取"不同意"误判为 True**：`chat_generate.py` 和 `chat_generate_contract.py` 的布尔提取逻辑先检查 `yes_words`（含"同意"），`any(w in text for w in yes_words)` 子串匹配导致"不同意"中"同意"被命中返回 True。改为先检查否定词（"不同意"/"反对"/"否"/"没有"/"不对"），再检查肯定词；同时移除过于宽泛的"不"（"不错"也会误判）。
- **🐛 修复 extract_enum 反向子串匹配过于宽泛**：`extract_enum` 的 `text_lower in opt.lower()` 检查用户输入是否为选项的子串，导致"甲"匹配"甲方"、"不"匹配"不同意"等误判。删除反向匹配，仅保留正向匹配（选项是用户输入的子串）。
- **✅ 新增 28 个回归测试**：`tests/test_optimization_v113.py` 涵盖 4 类 bug 的全部修复路径 + 端到端集成验证。全套 **242 通过 1 跳过**（214 → 242）。

## v1.1.2 更新日志（2026-08-08）

本版本聚焦**测试覆盖扩充与缺陷修复**，新发现并修复 5 类真实缺陷。

- **🐛 修复 audit_document.py 语法错误（阻断）**：原 line 678+ 存在重复的 DOC-210 元数据检查代码块（`md = doc.metadata or {}`），缩进错误导致 `IndentationError: unexpected indent`。后果：`audit_announcement.py --input xxx.docx|.pdf` 直接抛"文档审核模块加载失败"SystemExit，**整条 PDF/Word 审核路由完全失效**。修复后删除重复代码块，PDF/docx 路由恢复。
- **🐛 修复 audit_contract.cn_amount_to_number 亿级/万亿级计算错误**：原实现遇到亿/万亿时会丢弃万段累积值，导致 `壹仟亿元` → 1000（应为 1e11）、`壹拾万亿元` → 100000（应为 1e13）、`玖仟玖佰玖拾玖亿元` → 9e8（应为 9.99e11）等。现重构为"先识别万亿复合 → 再按亿/万切段 → 段内 parse_segment"三阶段解析，36 个测试覆盖 100亿~1000万亿。
- **🐛 修复 chat_generate._cn_num_to_int 多位数中文数字解析错误**：原实现按"遇数字累加 current"模型，导致 `二〇二六`（年份）返回 6、`二十三` 返回 203。现改为递归切分：单位前段按十进制连接数字，单位后段递归解析，10 个测试覆盖年份/十/百/单数字。
- **🐛 修复 chat_generate.extract_company_name 短公司名识别失败**：正则 `[{2,30}?]` 要求公司名前缀至少 3 个字符，`某某有限公司`、`某某集团` 这类 2 字简称全部漏识别。改为 `[{0,30}?]` 后短简称正常命中，长简称无回归。
- **🐛 修复 contract_risk_analysis.analyze_imbalance 单方加重模式覆盖不足**：原模式库仅列 4 种特定短语（'甲方不承担任何责任' 等），漏掉'甲方承担一切责任和风险'、'甲方承担全部损失'、'乙方承担所有费用'等高频霸王条款措辞。扩充模式库 12 条，覆盖承担一切/全部/所有 + 单方加重场景。
- **✅ 新增 40 个回归测试**：`tests/test_bugfix_v112.py` 涵盖 5 类 bug 的全部修复路径 + 端到端 PDF/docx 路由验证。全套 **212 通过 1 跳过**（172 → 212）。

## v1.1.0 更新日志

本版本新增**合同全流程管理能力**，支持合同搜索、生成、审核、风险分析、条款对比，复用现有公告架构，支持离线大模型。

- **新增合同模板体系**：
  - 合同模板 JSON Schema：`assets/templates/contracts/_schema.json`
  - 5 类合同模板：采购合同、销售合同、服务合同、劳动合同、借款合同、通用合同
  - 合同专用字段：地址、电话、身份证号、日期范围等
  - 合同条款结构：前言、定义、标的、价款、交付、验收、质保、违约、保密、知识产权、终止、争议、不可抗力、签署栏

- **新增合同审核引擎（`scripts/audit_contract.py`）**：
  - 10 组确定性规则：条款完整、主体信息、金额财务、日期期限、违约责任、风险条款、法律引用、措辞规范、格式规范、自定义
  - 合同专用规则：必备条款检查、大小写一致性、违约金比例、法律引用时效性
  - 支持本地 LLM 语义复核：`--llm local`
  - 风险模式库：`rules/contract-risk-patterns.json`
  - 敏感词库：`rules/contract-sensitive-words.json`

- **新增对话式合同生成（`scripts/chat_generate_contract.py`）**：
  - 交互式字段收集：逐组询问，支持自然语言提取
  - 日期、金额、公司名、地址、电话、身份证号自动识别
  - 枚举选项匹配、布尔值判断
  - Markdown 合同生成

- **新增合同 Word 生成（`scripts/generate_contract_docx.js`）**：
  - 合同专用排版：A4 纵向，页边距 3cm
  - 条款自动编号
  - 签署栏专用格式

- **新增合同搜索（`scripts/search_contract.py`）**：
  - 3 个数据源：市场监管总局合同示范文本库、行业协会合同范本、法院裁判文书网
  - 本地模板库搜索
  - 按合同类型筛选

- **新增合同风险分析（`scripts/contract_risk_analysis.py`）**：
  - 六维风险分析：条款缺失、权利义务失衡、法律合规、财务、履约、争议
  - 风险分数计算（0-100）
  - 风险等级判定（高/中/低）

- **新增合同条款对比（`scripts/contract_diff.py`）**：
  - 条款自动提取
  - 关键条款差异识别
  - 相似度计算

- **新增参考文档**：
  - `references/contract-types.md`：合同类型全表与选择指引
  - `references/contract-audit-rules.md`：合同审核规则详细说明
  - `references/contract-dialogue-flow.md`：合同对话流程编排
  - `references/contract-risk-guide.md`：合同风险指南

- **新增测试**：
  - `tests/test_contract_generate.py`：合同生成测试（模板加载、字段提取、Markdown 生成）
  - `tests/test_contract_audit.py`：合同审核测试（审核规则、风险分析、条款对比）

## v1.0.9 更新日志

本版本聚焦**本地离线能力全面增强**：模板自维护、审核条件自维护、本地大模型离线支持。

- **本地大模型离线支持（新增 `scripts/local_llm.py`）**：
  - 自动探测本地 LLM 端点（Ollama、LM Studio、llama.cpp、vLLM）
  - OpenAI 兼容 API，支持 chat/completions 接口
  - 离线语义复核：`audit_announcement.py --llm local --semantic-brief brief.md`
  - 模板建议提取：`manage_templates.py extract --input 公告.md --llm`
  - 环境变量 `ANNOUNCEMENT_LLM_ENDPOINT` 支持自定义端点
  - CLI 诊断工具：`python scripts/local_llm.py test`
  - 优雅降级：本地大模型不可用时，离线确定性审核不受影响
- **模板自维护增强（新增 `scripts/manage_templates.py`）**：
  - `list` / `show` / `validate` / `export` / `import` / `backup` / `stats` / `edit`
  - 从公告文本提取模板结构：`extract --input 公告.md [--llm]`
  - 全库校验：`validate --all`
  - 一键备份：`backup --output ./backups/`
  - 字段编辑：`edit --id xxx --field "fonts.body.font.cn" --set '"SimSun"'`
- **审核条件自维护增强（`manage_audit_rules.py` 新增 + `rules/rule-presets.json`）**：
  - 4 套规则预设：严格披露 / 政府公文 / 基金报告 / 基础质量
  - `presets` 列出可用预设，`preset --name xxx` 一键加载
  - `batch-test` 批量测试：对目录中所有公告运行启用规则
- **环境检测增强（`env_check.py`）**：
  - 自动探测本地大模型可用性
  - 如可用则显示端点、模型名称
- **关键约束更新**：
  - 本地大模型仅用于语义复核和模板建议增强，核心审核和生成不依赖任何 LLM
  - 默认超时 3 秒/端点，无本地 LLM 时静默降级，不阻断流程

## v1.0.8b 更新日志

本版本聚焦**深度审核规则补充与缺陷修复**，新增 6 条深度审核规则，并修复新增规则引入的 4 个缺陷。

- **➕ 新增深度逻辑审核 3 条**：
  - `LOG-010` 分项百分比加总校验：持股/股权/占比等 ≥3 个分项加总偏离 100% 时提示（<80 或 >120 报警告级；80-95 或 105-120 报建议级，避免静默放过加总失衡）
  - `LOG-011` 增长率与绝对增长额矛盾：自动做万/亿单位归一化后比对，混合单位（基期亿元 + 增长额万元）不误报
  - `LOG-012` 每股指标校验：披露 EPS 与 净利润/总股本 计算值偏差 >20% 时提示基本/稀释口径可能不一致
- **➕ 新增措辞/相关性/日期各 1 条**：
  - `WORD-013` 中英文术语混用（EPS/ROE/PE/PB/IPO 等建议改为中文规范术语）
  - `REL-010` emoji/表情符号（❤⭐，错误级）+ 版权/商标符号（©®™，建议级确认保留）
  - `DATE-011` 定期报告发布日期早于报告期截止日（报告期数据尚未产生）
- **🐛 修复 4 个缺陷**：
  - REL-010 重复报告：❤ 同时命中 emoji 与特殊符号两个正则产生一条错误级 + 一条建议级，现仅报错误级一条，不再重复
  - DATE-011 发布日误取：短文档最后 10 行含正文时把"报告期：2026年1月1日…"误当发布日期，改为复用落款识别（`detect_signature_dates`，天然排除"报告期/期间"行）
  - DATE-011 半年报误判：`'年度' in text` 对"半年度"子串误命中，半年报截止日错判为 12-31（8 月发布被误报），改为半年度优先判定 + 完整区间按结束日判定
  - LOG-011 混合单位误算：基期"亿元"、增长额"万元"时计算偏差上千倍，现统一归一化到万元
- **✅ 测试**：新增 `tests/test_v108b_deep.py` 深度规则用例（7 条）+ 本次 6 条修复回归用例，全套 **78 通过 1 跳过**（跳过项为 node_modules 集成验证，精简包不内置依赖）。

## v1.0.8 更新日志

本版本聚焦**公告审核功能全面强化**，新增 12 条审核规则、扩充词库、新增文档检测项，并新增 3 条实用的默认自定义规则。

- **增强逻辑审核 3 条**：
  - `LOG-007` 金额大小写不一致：大写（壹仟万元整）与阿拉伯数字（5,000万元）不匹配时报告
  - `LOG-008` 三会决议矛盾：董事会通过但股东大会否决/监事会有异议时标记语义复核
  - `LOG-009` 关联交易审议权限：大额关联交易（>3000万元）仅董事会审议、未提及股东大会时提示
- **增强措辞审核 2 条 + 词库扩充**：
  - `WORD-011` 法律条文引用缺少书名号（"根据公司法"应为"根据《公司法》"）
  - `WORD-012` 同一段落内万元/亿元金额单位混用提示
  - `WORD-004` 错别字词库新增 21 条（股分/拔付/年未/损溢/拔露/市赢率 等金融公文高频错误）
- **增强无关内容审核 2 条 + 模式扩充**：
  - `REL-008` AI 生成痕迹检测（"根据我的理解""请注意，以上内容仅供"等 9 种模式）
  - `REL-009` 个人信息泄露检测（身份证号/手机/银行卡/住址），董监高简历等合法披露语境自动豁免
  - `REL-001` 模板残留模式扩充 12 条
- **增强日期审核 1 条**：
  - `DATE-010` 落款日期与正文全部事件日期逐一比对（含事件关键词上下文检测）
- **增强文档格式审核 3 条**：
  - `DOC-116` docx 图片异常检测（文件 < 1KB 的损坏/低分辨率图片）
  - `DOC-211` PDF 图片分辨率过低检测
  - `DOC-212` 文本异常控制字符检测（编码损坏残留）
- **自定义规则库新增 3 条默认规则**：
  - `USER-005` 公告须含董事会保证声明（默认停用）
  - `USER-006` 禁用网络营销浮夸用语（重磅/史诗级/吊打/yyds 等 14 词，默认启用）
  - `USER-007` 大额数字须加千分位逗号（默认停用）
- **修复 5 个缺陷**：
  - REL-009 合法披露语境豁免窗口过宽（50字变30字），避免误豁免
  - DATE-010 短文本尾部判断失效（尾部行数>全文时修复边界）
  - LOG-007 大写金额正则最小匹配长度过长（4变3字符）
  - LOG-009 无需/不需/不必 否定语境误识别
  - COMP-001 占位符检测回归确认
- **测试**：新增 `tests/test_v108_features.py`（13 用例），全套 61 通过 1 跳过。

## v1.0.7 更新日志

本版本聚焦**公告审核功能强化**，修复 2 个真实 bug 并扩展规则能力：

- **🐛 修复 DATE-001 短公告漏报**：`detect_event_dates` 原以"最后 15 行"判定落款区，导致 ≤15 行的短公告中正文事件日期全部被误判为落款区，落款日期早于正文事件检测不到。现改为按"事件日期行号 < 首个落款日期行号"判定，短公告同样生效。
- **🐛 修复 DATE-003 误报**：`公告日期：X`/`发布日期：X` 等正文明示日期不再被误判为落款日期（此前会触发"多个互不相同的落款日期"）。
- **➕ 新增 LOG-006 数据勾稽一致性**：检测同一指标（注册资本/交易作价/发行股份数量/持股比例/募集资金总额/每股派息）在正文多处数值不一致；规则驱动，指标配置在 `rules/logic-balance.json`，自动做万/亿单位换算，加指标不改代码。
- **➕ 自定义规则新增 3 种类型**（共 11 种）：`number_consistency`（多处数值应一致）、`required_block`（正文须含指定区块标题）、`count_range`（关键词出现次数范围）；`manage_audit_rules.py` 同步支持 `--patterns`/`--keyword` 参数。
- **➕ 扩充措辞词库**：WORD-004 错别字新增 18 条（转帐/布署/按排/担误/幅射/分岐 等金融公文高频错误）；WORD-001 口语化、WORD-002 夸大、WORD-003 模糊各补多条；敏感词通用组新增 5 词（零风险/预期回报/高额回报/稳赚/收益翻倍）。
- **📚 补齐参考文档**：新增 `references/semantic-audit.md`（语义复核六维清单）与 `references/custom-audit-rules.md`（自定义规则 schema 与对话式添加）；`references/audit-rules.md` 重写为 9 组规则完整清单（含 DATE/WORD/REL/DOC/USER/LOG-006）。
- **✅ 测试**：新增 `tests/test_audit_strengthen.py`（8 用例：日期 bug 回归、LOG-006、自定义新类型、措辞扩充词），全套 52 通过 1 跳过。

## v1.0.6 更新日志

本版本聚焦代码质量与可移植性优化：

- **SKILL.md 去硬编码**：移除所有用户特定绝对路径，统一使用 `scripts/_paths.py` 的 `SKILL_DIR` 和 `resolve_sys_py311()` 自动推导。
- **路径解析去重**：`env_check.py` 复用 `_paths.resolve_sys_py311()` 替代重复的 `SYS_PY_CANDIDATES` 列表，消除双源路径探测。
- **mx-search 路径可移植**：`search_announcement.py` 默认路径改为 `Path.home()/.zcode/skills/mx-search/mx_search.py` 自动探测，替代硬编码用户路径。
- **requirements.txt**：新增分层的 Python 依赖声明文件（核心 / OCR / 可选增强三层），填补缺少集中依赖管理的空白。
- **类型注解修正**：`learning_engine.py` 的 `_load_json()` 返回类型从无效 `any` 改为正确的 `Any`。
- **重复输出修复**：`crawl_announcement.py` 的 `main()` 移除冗余的 stdout 全量 JSON 打印，仅输出摘要信息。
- **体积压缩至 1.3 MB**：删除 `node_modules/`（11 MB），改为 `setup.sh --install` 按需安装。技能包体积极限精简，远低于 10 MB 目标。
- **清理缓存**：移除所有 `__pycache__/` 目录和 `.pyc` 字节码文件；`_paths.py`、`conftest.py` 和 `tests/__init__.py` 顶层设置 `sys.dont_write_bytecode = True` 防止再生。
- **关键约束更新**：SKILL.md 中"所有脚本绝对路径调用"改为"通过 `scripts/_paths.py` 推导，禁止硬编码绝对路径"。

## v1.0.5 更新日志

本版本聚焦 BUG 修复、可移植性与代码质量优化：

- **条件变量渲染修复**：`board-resolution` 等模板使用的 `${var:+content}` 条件语法此前不被三个渲染器（generate_docx.js / render_html_preview.py / render_markdown_preview.py）支持，导致正文残留 `${venue:+在 ...}` 破损语法。现已统一实现条件块展开（var 有值且非空时展开 content，否则整段移除），并补充单元测试。
- **路径硬编码可移植化**：新增 `scripts/_paths.py` 集中提供 `SKILL_DIR`（`__file__` 推导）与 `resolve_sys_py311()`（环境变量 `ANNOUNCEMENT_SYS_PY311` 优先 → LOCALAPPDATA 探测 → 回退当前解释器）。13 个脚本与 setup.sh 的硬编码绝对路径全部改为可移植推导，技能包可在任意目录、任意用户环境下运行。
- **退出码死逻辑修复**：`batch_import_zip.py` 的 `return 0 if not failed else 0` 改为 `return 0`。
- **测试 main() 修复**：`test_v103_features.py` 的手动 runner 引用不存在的函数名导致 `NameError`，已修正为 `test_scan_handles_optional_noto_fonts`。
- **文档勘误**：`dialogue-flow.md` 搜索降级顺序由错误的"opencli→mxsearch→cninfo"更正为实际的"cninfo→opencli→mxsearch"；多处硬编码 Python 路径示例改为通用描述。
- **Excel 列宽修复**：`export_library.py` 列号 >26 时回退到 "A" 列互相覆盖，改用 `openpyxl.utils.get_column_letter` 正确生成多字母列名。
- **learning ID 防撞**：`learning_engine.py` 的 4 处时间戳 md5 ID 改用 `uuid4`，消除同微秒撞 ID 风险（内容 hash 去重逻辑保持不变）。
- **disclosure_header 预设回退**：模板未定义 `disclosure_header` 时，generate_docx.js 与 render_html_preview.py 回退到预设层配置，使 `listed-disclosure` 预设的披露头真正生效；预设 text_template 统一为 `${}` 语法。
- **SYS_PY311 降级提示**：`batch_import_zip.py` 解析失败时若 SYS_PY311 回退到默认 python，给出设置 `ANNOUNCEMENT_SYS_PY311` 的明确提示。
- **清理学习模板残留**：将学习产物 `learned-f20bd775.json` 移出主模板库至 `assets/library/crawled/` 存档，避免污染模板库（模板数 94 → 93，全部通过 Schema 校验）。

## v1.0.4 更新日志

本版本统一采用“免密钥优先”策略：核心生成、内容审核、模板管理、公开源搜索、本地文档解析均不依赖密钥；妙想搜索与云端视觉识别仅作为用户主动启用的可选增强。默认安装脚本不再强制安装云端依赖。

## v1.0.3 更新日志

本轮新增三大功能：字体管理（检测修复 + 开源字体下载/用户级安装）、压缩包批量上传解析入库（分支 F）、公告内容审核（确定性规则引擎）。新增 `tests/test_v103_features.py`。

### 🔤 字体检测修复与字体管理
- `env_check.check_fonts()` 复用 `font_registry.scan_system_fonts()`，修复 msyh/simfang/stxingka 等真实已装字体的误报缺失。
- `font_registry` 的 `name_map` 补充 `stxingka`、`notoserifsc`/`notosanssc`/`sourcehanserifsc`/`sourcehansanssc`；`scan_system_fonts()` 递归扫描 `assets/fonts/`；SimSun/SimHei/STXiaoBiaoSong 回退链加入 Noto/Source Han 开源字体兜底。为控制技能包体积，开源字体不随包内置，需要时通过 `install_fonts.py --download` 按需下载。
- 新增 `scripts/install_fonts.py`：`--list` 列出 `assets/fonts/` 字体；`--download` 下载开源 Noto Sans SC / Noto Serif SC（SIL OFL）到 `assets/fonts/open/`；`--install` 用户级安装到当前用户的字体目录（免管理员），装完自动刷新 `font-registry.json`。

### 📦 压缩包批量上传解析入库（分支 F）
- 新增 `scripts/batch_import_zip.py`：压缩包解压（旧编码→新编码 修中文乱码、防路径穿越、跳过 `__MACOSX`）→ 按类型解析（pdf/图片/docx/txt/md/html）→ 自动分类 + 机构推断 → 本地数据库入库（按内容指纹去重）→ 可选 `--learn-templates` 生成模板候选。
- 批次目录 `assets/library/crawled/<zip名>-<日期>/`，写 `_classification.json` 供用户确认；模板候选确认后 `manage_library.py add --file` 导入主模板库。详见 `references/zip-import.md`。

### ✅ 公告内容审核
- 新增 `scripts/audit_announcement.py` + `rules/audit-rules.json` + `rules/sensitive-words.json`：四组确定性规则（完整性 / 逻辑 / 格式 / 合规），按机构类型映射敏感词组、可按机构"覆盖"关闭规则组；输出五段式报告（通过/有条件通过/不通过），有错误级问题退出码 1。已接入分支 A 导出前环节。详见 `references/audit-rules.md`。

## v1.0.2 修复日志

本轮按 6 大类修复了解析、爬取、生成、库管理、环境检测与文档的一致性问题，并新增 `tests/test_v102_fixes.py`（15 个用例全部通过）。

### 🔧 解析流水线架构统一与 learn-template 双键兼容
- `learning_engine.cmd_learn_template` 同时兼容爬取输出的英文键（`title`/`content_markdown`/`tables.columns`/`stock_code`）和文档/图像解析输出的中文键（`标题`/`正文markdown`/`表格.rows`/`元信息.stock_code`）；表格无 `columns` 时用 `rows` 首行作表头。
- `template_id` 哈希加入正文前 500 字，空标题用文件名/"未命名"兜底，不再恒为 `learned-d41d8cd9`。

### 🔧 爬取脚本 6 项修复（公告爬取 / 机构批量爬取）
- `_ms_to_date` 正确转换公开接口的毫秒时间戳，空/None/非数字容忍不抛错。
- `_build_template_from_item` 从正文提取多个"标签：值"字段并按标签去重。
- `crawl_announcement.extract_content` 删除跨正文的全局去重，"特此公告"等非相邻重复段落全部保留（仅保留相邻去重）。

### 🔧 模板查找慢路径与预览层级编号统一
- `generate_docx.js` 文件名直查失败时递归扫描 `assets/templates/` 匹配内部 `template_id`，与两个预览脚本行为一致。
- 排版与网页预览脚本统一以模板 `section.level` 为准（缺省按递归深度兜底），仅当模板显式提供 `numbering` 时才加编号前缀，两个预览的标题层级序列一致。

### 🔧 排版文件 / 库管理 / 导出修复
- 标记语言转换器有序列表按出现顺序重编号（重复/错乱编号修正为 1,2,3…）；无序列表不再把后续的 `1. xxx`、`---`、`<div>` 吞为续行。
- 库管理 `add-record` 先按内容指纹查重，命中则更新而非重复插入；无网络位置记录的指纹退化为内容指纹，不再互撞。

### 🔧 环境检测 / 网页转文档 / 爬取 / 字体修复
- `env_check.branches_ready.B_search` 去掉 `or True`，如实反映 `bool(default_py)`。
- `font_registry.resolve_font` 先把中文别名（"微软雅黑"/"宋体"/"仿宋"）归一化到回退链主键，含 CJK 的未知字体名一律兜底 SimSun；`name_map` 补充 `simyou`/`simli`。

### 🔧 文档一致性与基金目录拆分
- 基金类模板拆分为 `fund-public` / `fund-private` 两个目录，文档与参考手册同步更新。
- 新增 `tests/validate_templates.py`：对全部 93 个模板做结构校验。

## v1.0.1 修复日志

### 🐛 字体注册脚本列表输出垃圾文件名
**症状**：`python scripts/font_registry.py --list` 输出一堆 `8514fix` 等二进制字体文件名碎片，而不是标准字体名。
**根因**：`scan_system_fonts()` 直接把 `f.stem`（如 "8514fix"）当作字体名加入 `available` 集合，且 `name_map` 中有 `garabond` 拼写错误（应为 `garamond`）。
**修复**：只加入从 `name_map` 中识别到的标准字体名；修正 `garabond` 拼写。

### 🐛 中文字体兜底到 Arial 显示为方框
**症状**：用户配置 "Microsoft YaHei" 但系统没装时，回退到 Arial，导致中文字符显示为方框。
**根因**：`resolve_font()` 兜底逻辑 `any(c in requested for c in ["Sim","宋","Fang","仿","Kai","楷"])` 匹配不上 "Microsoft YaHei" 这种纯中文拼音名，被错误归类为英文。
**修复**：根据字体名是否在 `FONT_FALLBACK_CHAINS` 字典中判断中英文；中文一律兜底到 SimSun，英文兜底到 Arial。

### 🐛 库管理列表中文列宽错位
**症状**：`list` 命令输出表格时，机构类型/公告类型列的中文与英文对齐错乱。
**根因**：用 `:<40` 等固定宽度格式化，但中文字符显示宽度是英文的 2 倍。
**修复**：新增 `_display_width()` / `_pad()` / `_truncate()` 三个工具函数，按 CJK 实际显示宽度对齐。

### 🐛 模板添加静默覆盖
**症状**：再次添加同名模板时静默覆盖，用户不知情。
**修复**：先查询检查，存在时打印 `⚠ 模板已存在 ... 将覆盖` 提示。

### ✅ 测试覆盖
新增 `tests/test_v101_fixes.py`，12 个测试用例全部通过：字体扫描、字体解析（含中文/英文兜底）、CJK 表格对齐、模板覆盖提示、环境检测报告完整性。
