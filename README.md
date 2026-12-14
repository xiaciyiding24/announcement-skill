# announcement-skill

<a id="top"></a>

![封面：公告与合同 合规生成器 — Announcement & Contract Generator](assets/cover.png)

> **中文** · 93 套公告模板 × 25 类机构，三引擎确定性合规审核，逐条给出合同修改依据。
>
> **English** · One tool for institutional announcements, disclosures, official documents and contracts: 93 templates, 25 institution types, deterministic three-engine compliance review, contract audit and 28 stdio MCP tools — no API key by default.

**中文** · [English](#english)

---

<!-- quickstart:start -->
## ⚡ 30 秒上手

1. **让 Agent 自己装（推荐）**：把本仓库链接发给支持 `SKILL.md` 的 Agent（Claude Code / Codex / WorkBuddy 等），然后说：

   > 帮我安装这个 Skill：https://github.com/xiaciyiding24/announcement-skill。阅读 SKILL.md 后，用 announcement-skill 帮我起草一份股东大会通知，并做一次合规审核。

2. **或者手动加载**：`git clone https://github.com/xiaciyiding24/announcement-skill.git`，把仓库根目录（`SKILL.md` 所在处）放入你的 Agent Skills 目录。

**环境**：Python · 默认无需 API Key · [English quick start ↓](#english) · [回到顶部 ↑](#top)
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

MIT
## English

**Announcement & contract generator with compliance management (v1.5.1).** One tool for institutional announcements, disclosures, official documents and contracts: 93 announcement templates × 25 institution types, public-source announcement search, local PDF/image parsing, deterministic 3-engine compliance review (wording/logic/format), clause-level contract audit with replacement wording, six-dimension risk analysis, template-library management and a stdio MCP server exposing 28 tools. No API key required by default.

<p align="right"><sub><a href="#top">↑ 中文 / Back to top</a></sub></p>
