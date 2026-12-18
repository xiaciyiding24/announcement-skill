# announcement-skill

<a id="top"></a>

![封面：公告与合同 合规生成器 — Announcement & Contract Generator](assets/cover.png)

> **中文** · 公告与合同生成：93 套模板 × 25 类机构，三引擎合规审核、合同逐条审查，28 个 MCP 工具，默认免 Key
>
> **English** · Announcement and contract generator: 93 templates across 25 institution types, three-engine compliance review, clause-level contract audit, 28 MCP tools, no API key

**中文** · [English](#english)

---

<!-- quickstart:start -->
## ⚡ 30 秒上手 · 30-second quickstart

**1. 让 Agent 自己装（推荐）**：把本仓库链接发给支持 `SKILL.md` 的 Agent（Claude Code / Codex / WorkBuddy 等），直接说：

> 帮我安装这个 Skill：https://github.com/xiaciyiding24/announcement-skill。阅读 SKILL.md 后，用 announcement-skill 帮我起草一份股东大会通知，并做一次合规审核。

**Let your Agent install it (English)**: send this repo URL to a `SKILL.md`-compatible Agent and say:

> Install this skill: https://github.com/xiaciyiding24/announcement-skill. Read SKILL.md and help me with my first task.

**2. 下载 ZIP / Download ZIP**

[![Download ZIP](https://img.shields.io/badge/Download_ZIP-2ea44f?style=for-the-badge&logo=github&logoColor=white)](https://github.com/xiaciyiding24/announcement-skill/releases/latest/download/announcement-skill.zip) [![All 29 Skills](https://img.shields.io/badge/All_29_Skills-0969da?style=for-the-badge&logo=github&logoColor=white)](https://github.com/xiaciyiding24/xiaciyiding24)

⭐ [喜欢就点个 Star / Star this repo](https://github.com/xiaciyiding24/announcement-skill/stargazers) — 你的 Star 会帮助更多人发现这个 Skill。/ Your star helps more people discover it.

解压后，把仓库根目录（`SKILL.md` 所在处）放进 Agent 的 Skills 目录；也可以从命令行安装：

```bash
git clone https://github.com/xiaciyiding24/announcement-skill.git
```

**English**: unzip the download and put the repository root (where `SKILL.md` lives) into your Agent’s skills directory, or run the git clone command above.

**环境 / Requires**：Python · no API key required by default · [完整说明 / Docs ↓](#english) · [回到顶部 / Top ↑](#top)
<!-- quickstart:end -->

---
公告与合同生成管理（v1.5.1）。面向各类机构的公告、披露、公文、合同一体化生成与合规管理工具。

## 核心能力

- **本地模板生成**：93 套公告模板 × 25 类机构
- **公开源公告搜索**：检索历史公告入库
- **文档解析**：PDF 与图片本地解析入库
- **确定性合规审核**：措辞、逻辑、格式三引擎
- **合同生成与审核**：逐条列出风险点、依据和可直接替换的修改条款
- **六维风险分析** 与条款对比
- **模板库管理**：压缩包批量导入
- **MCP Server**：以 stdio 暴露 28 个工具供 agent 直接调用

## 示例指令

- 「按上市公司口径起草一份半年度业绩预告，附董事会风险提示和三段式预览」
- 「审核这份采购合同，逐条列出风险点、依据和可直接替换的修改条款」
- 「从公开源检索我单位的历史公告，挑三份典型存进本地模板库」

**默认免 API Key**。

## 目录结构

```
templates/    # 93 套公告模板
scripts/      # 生成/审核/检索脚本
rules/        # 合规规则
presets/      # 机构预设
references/   # 方法论文档
```

## License

MIT License © 2026 xiaciyiding24 · 可自由使用、复制、修改、合并、发布、分发、再许可及销售，须保留版权与许可声明。见 [LICENSE](LICENSE)。
## English

**Announcement & contract generator with compliance management (v1.5.1).** One tool for institutional announcements, disclosures, official documents and contracts: 93 announcement templates × 25 institution types, public-source announcement search, local PDF/image parsing, deterministic 3-engine compliance review (wording/logic/format), clause-level contract audit with replacement wording, six-dimension risk analysis, template-library management and a stdio MCP server exposing 28 tools. No API key required by default.

<p align="right"><sub><a href="#top">↑ 中文 / Back to top</a></sub></p>
