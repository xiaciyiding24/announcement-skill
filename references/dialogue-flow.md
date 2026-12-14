# 对话流程与 DOCX 排版

分支 A/B/C/D 的详细交互流程，以及导出 DOCX/PDF 时的排版口径。skill 启动后按此编排与用户对话。

## 通用开场

每次启动先跑 `bash setup.sh` 检测环境，然后根据用户输入识别意图。无法判断时用 AskUserQuestion 提供 4 个分支选项。

## 分支 A: 生成公告

### A.1 选机构类型
- 用 AskUserQuestion 列出 25 类机构（分组展示：企业类/金融类/政府公共类/其他类）
- 用户描述含关键词时自动匹配（见 `announcement-types.md` 末尾的选择指引）
- 确认后进入 A.2

### A.2 选公告类型
- 根据已选机构类型，列出该机构适用的公告类型（见 `announcement-types.md`）
- 用 AskUserQuestion 展示（如选了 listed-company，列出年报/季报/决议/分红等）
- 加载对应 `templates/<机构>-<类型>.json`
- 若模板不存在，提示：
  - "该公告类型暂无模板，是否走分支 B 搜索同类公告样本？"
  - "或走分支 C 上传您已有的公告样本？"
  - "或我根据通用公告格式临时生成？"

### A.3 对话收集信息
- 读取模板 JSON 的 `fields` 数组
- 按字段顺序用 AskUserQuestion 批量询问（一次最多 4 个字段，分批）
- 每个字段按 type 提供合适输入方式：
  - string/text: 文本输入
  - number/currency: 数字输入
  - date: 日期选择
  - enum: 单选
  - table: 引导用户描述表格行列
- 必填字段（required=true）缺失时再次询问
- 提供合理默认值（如 publish_date 默认今天）
- 收集完成后汇总展示，让用户确认或修改

### A.4 选风格预设
- 3 套预设（government-redhead/listed-disclosure/commercial-clean）任选
- 按机构类型推荐默认（见 `font-library.md` 末尾的选择指引）
- 或选"自定义"：用 AskUserQuestion 逐项配置标题/小标题/正文/表格的字体字号
- 自定义时展示可用字体（从 font-registry.json 读取实际可用字体）

### A.5 三段式预览

#### (a) Markdown 结构预览
- 调用 `python scripts/render_markdown_preview.py --template <id> --data <data.json> --output <preview.md>`
- 在对话内展示公告骨架（标题/章节/字段/表格列）
- 让用户确认结构无误

#### (b) HTML 排版预览
- 调用 `python scripts/render_html_preview.py --template <id> --data <data.json> --output <preview.html> --preset <preset>`
- 用 `start <preview.html>` 打开浏览器
- 让用户在浏览器中查看真实排版效果

#### (c) 用户确认细节
- 用 AskUserQuestion 确认：
  - 字体字号是否满意？（如不满意，回到 A.4 自定义）
  - 表格列宽是否合理？
  - 是否需要图表？（如需要，描述图表类型和数据）
  - 标题/落款/日期格式是否正确？

### A.6 导出
- 生成 Word: `node scripts/generate_docx.js --template <id> --data <data.json> --output <output.docx>`
- 转 PDF: `python scripts/convert_pdf.py --input <output.docx> --output <output.pdf>`
- 输出到用户指定路径（默认 `output/` 目录）
- 报告生成的文件路径和大小

## 分支 B: 搜索扩充库

### B.1 明确搜索需求
- 用 AskUserQuestion 确认：
  - 搜索关键词是什么？（如"贵州茅台 2024 分红派息"）
  - 证券代码？（如已知）
  - 公告类型？（如已知，用于 cninfo category 过滤）

### B.2 执行搜索（降级链）
- 调用 `python scripts/search_announcement.py --query "<关键词>" --stock <代码> --category <类型>`
- 脚本自动按 cninfo -> opencli -> mxsearch 降级（免 Key 优先；mxsearch 仅在 MX_APIKEY 配置时启用）
- 展示搜索结果列表（标题/日期/来源/URL）

### B.3 用户确认
- 用 AskUserQuestion 让用户选择要入库的公告（多选）
- 或让用户提供其他 URL

### B.4 解析入库
- 对选中公告走分支 C 的解析流程
- 解析后让用户确认正文无误
- 入库 SQLite + 存档原文

## 分支 C: 上传解析入库

### C.1 类型探测
- 用户提供 PDF/图片/链接
- 按扩展名或 URL scheme 探测类型

### C.2 解析
- PDF: `python scripts/parse_pdf.py --input <file> --output <result.json>`（用系统 Python 3.11，路径见 setup.sh 检测结果或环境变量 `ANNOUNCEMENT_SYS_PY311`）
- 图片: `python scripts/ocr_image.py --input <img> --output <result.json>`（用系统 Python 3.11，路径见 setup.sh 检测结果或环境变量 `ANNOUNCEMENT_SYS_PY311`）
- 链接: `python scripts/crawl_announcement.py --url <url> --output <result.json> --download-pdf <pdf>`

### C.3 用户确认
- 展示解析结果（标题/日期/正文摘要/表格/置信度）
- 让用户确认或手动修正
- 低置信度（<0.6）的页面提示用户复核

### C.4 入库
- 调用 `python scripts/manage_library.py add --file <template.json>`（若生成模板）
- 或直接存档到 `library/crawled/`
- 更新 SQLite crawled_records 表

## 分支 D: 管理模板库

### D.1 浏览
- `python scripts/manage_library.py list --institution <类型>`
- 用 AskUserQuestion 让用户选筛选维度（机构/类型/预设）

### D.2 导出
- `python scripts/export_library.py --output <zip> --institution <类型>`
- 报告导出路径和内容

### D.3 其他操作
- 添加/删除模板（`manage_library.py add` / `delete`），重建索引用 `manage_library.py scan`

## 交互原则

1. **渐进披露**：不一次性问所有问题，按流程分步确认
2. **合理默认**：每个字段提供默认值，减少用户输入
3. **可回退**：任何步骤都可回到上一步修改
4. **批量询问**：用 AskUserQuestion 一次问 1-4 个相关问题，避免逐个询问
5. **明确反馈**：每步完成后展示结果，让用户知道进展
6. **错误兜底**：脚本失败时提供备选方案（如 LibreOffice 缺失时提示手动转 PDF）


> 本文合并了同主题的旧文档，相关分节见下方。

---

## docx-js 生成约定

Word 文档生成的技术细节。本 skill 用 docx-js（npm `docx` 包）生成 Word，再由 LibreOffice 转 PDF。

### 一、技术栈

| 组件 | 用途 | 调用方式 |
|------|------|---------|
| Node.js + docx | Word 生成主引擎 | `node scripts/generate_docx.js` |
| image-size | 图表嵌入按比例缩放 | npm 包 |
| LibreOffice | Word -> PDF 转换 | `python scripts/convert_pdf.py` |
| matplotlib | 图表生成（PNG） | Python（可选，首版用占位） |

### 二、调用约定

#### 路径推导
```bash
# SKILL_DIR 由 scripts/_paths.py 自动推导，无需硬编码绝对路径
# 使用时通过环境变量或相对路径调用
node "$SKILL_DIR/scripts/generate_docx.js" \
  --template <template_id> \
  --data <data.json> \
  --output <output.docx> \
  [--preset <preset_id>]

python "$SKILL_DIR/scripts/convert_pdf.py" \
  --input <output.docx> \
  --output <output.pdf>
```

#### 输入文件
- **template_id**：模板 ID（如 `listed-company-annual-report`），脚本自动扫描 `templates/` 查找
- **data.json**：用户数据，key 对应模板 `fields[].key`，value 为字段值
- **preset**（可选）：覆盖模板的 `style_preset`

#### 输出
- `.docx` 文件（Word）
- `.pdf` 文件（PDF，需 LibreOffice）

### 三、字体双映射

docx-js 的 `TextRun` 支持双字体配置：
```javascript
new TextRun({
  text: "公司2024年度净利润 ¥1,234,567.89元",
  font: { ascii: "Times New Roman", eastAsia: "SimSun" },
  size: 24,  // 半磅值，24 = 12pt
})
```

- `ascii`：西文字符用此字体
- `eastAsia`：中文字符用此字体
- `hAnsi`：高 ANSI 字符（设为同 ascii）
- `cs`：复杂脚本（设为同 ascii）

`generate_docx.js` 的 `buildFontConfig()` 函数从 `font-registry.json` 读取实际可用字体名（处理回退）。

### 四、字号表（半磅值）

docx-js 的 `size` 字段用半磅值（half-points）：

| 字号 | pt | 半磅值 | 用途 |
|------|----|----|------|
| 初号 | 42 | 84 | 大标题 |
| 小初 | 36 | 72 | 红头标题 |
| 一号 | 26 | 52 | 主标题 |
| 小一 | 24 | 48 | 副标题 |
| 二号 | 22 | 44 | 章标题 |
| 小二 | 18 | 36 | 红头副标题 |
| 三号 | 16 | 32 | 节标题/公文正文 |
| 小三 | 15 | 30 | 节标题 |
| 四号 | 14 | 28 | 子标题 |
| 小四 | 12 | 24 | 正文 |
| 五号 | 10.5 | 21 | 表格/注释 |
| 小五 | 9 | 18 | 页眉页脚 |

### 五、段落构建

`generate_docx.js` 的 `makeParagraph()` 函数：

```javascript
new Paragraph({
  children: [new TextRun({ text, font, size, bold, color, ... })],
  alignment: AlignmentType.JUSTIFIED,  // 对齐
  indent: { firstLine: 480 },          // 首行缩进（twips）
  spacing: {
    line: 312,        // 行距（twips，312 = 1.3倍）
    lineRule: "auto",
    before: 0,        // 段前
    after: 0,         // 段后
  },
})
```

#### 关键 twips 值
- 首行缩进 2 字符：宋体=480，雅黑=420，仿宋=640
- 行距 1.3 倍 = 312，公文固定 28pt = 560，1.5 倍 = 360
- 页边距：上下 2.54cm = 1440，左右 3.18cm = 1800

### 六、表格构建

`generate_docx.js` 的 `makeTable()` 函数：

```javascript
new Table({
  rows: [
    new TableRow({
      tableHeader: true,   // 表头跨页重复
      cantSplit: true,     // 防行拆分
      children: columns.map(col => new TableCell({
        width: { size: Math.floor(100/columns.length), type: WidthType.PERCENTAGE },
        shading: { type: ShadingType.CLEAR, fill: "D9D9D9", color: "auto" },
        children: [makeParagraph(col, headerFont)],
      })),
    }),
    ...dataRows,
  ],
  width: { size: 100, type: WidthType.PERCENTAGE },
  borders: { /* 单线灰色边框 */ },
})
```

- 列宽用百分比（WPS 安全）
- 表头 `tableHeader: true` 跨页重复
- 行 `cantSplit: true` 防拆分
- 底纹 `shading` 用于表头背景色

### 七、变量替换

模板 JSON 正文支持三种占位语法，生成链（`chat_generate`、两个预览器与两个 docx 生成器）行为一致：

| 语法 | 含义 | 示例 |
|------|------|------|
| `${key}` | 普通替换；值缺失时保留原占位符，由 COMP-001 审核兜底 | `${company_name}` |
| `${key:+内容}` | 条件块：`key` 有值（非空、非空数组、非 false）时输出内容，内容内可再嵌一层 `${...}` | `${chairman:+主持人：${chairman}\n}` |
| `${key:-内容}` | 缺省块：`key` 有值时输出值本身，否则输出内容（内容同样可含变量） | `${remark:-无}` |

默认块先于普通替换处理，因此 `${key:-${other}}` 不会把内层变量当成字面量。

```javascript
function substituteVars(text, data) {
  return text.replace(/\$\{(\w+)\}/g, (match, key) => {
    const val = data[key];
    if (val === undefined || val === null) return match;  // 保留原占位符
    return String(val);
  });
}
```

### 八、风格合并

`generate_docx.js` 的 `mergeFonts()` 函数处理 3 层字体配置：

1. **预设层**（`presets/*.json`）：整类文档默认字体
2. **模板层**（`templates/<机构>-<类型>.json` 的 `fonts` 字段）：
   - `inherits: "listed-disclosure"` 继承预设
   - 局部字段覆盖预设
3. **元素层**（暂未实现，预留扩展）

```javascript
// 模板继承预设 + 局部覆盖
if (templateFonts.inherits) {
  const base = loadPreset(templateFonts.inherits).fonts;
  const merged = { ...base };
  for (const k of Object.keys(templateFonts)) {
    if (k !== "inherits") {
      merged[k] = { ...(base[k] || {}), ...(templateFonts[k] || {}) };
    }
  }
}
```

### 九、文档结构

`buildDocument()` 函数构建顺序：
1. 披露头（上市公司专用，证券代码/简称/公告编号）
2. 红头（政务公文专用，机关名 + 红色分隔线）
3. 发文字号（政务公文）
4. 标题（H1）
5. 副标题
6. 正文章节（递归，支持 body/table/chart/subsections）
7. 落款（公司名 + 日期）

### 十、图表嵌入（首版占位）

首版图表用占位段落：
```javascript
elements.push(makeParagraph(`[图表: ${chart.type} - ${chart.title}]`));
```

后续迭代集成 matplotlib：
1. Python 生成 PNG（`matplotlib.savefig`）
2. 用 `image-size` 读真实尺寸
3. docx-js `ImageRun` 按比例嵌入

### 十一、自足性与外部 docx skill

本文件的约定已完整覆盖 Word 生成所需，现役实现就是 `scripts/generate_docx.js` 与 `scripts/markdown_to_docx.py`，**不需要读任何包外文件**：

| 需要的事 | 本包位置 |
|----------|----------|
| Table / TextRun / Styles 调用 | 本文「二、调用约定」「五、段落构建」「六、表格构建」+ `scripts/generate_docx.js` |
| 字号半磅表、字体双映射、首行缩进、行距 | 本文「三、字体双映射」「四、字号表（半磅值）」+ `presets/*.json` |
| 图表嵌入 | 本文「十、图表嵌入（首版占位）」 |
| GB/T 9704 公文排版口径 | `references/crawler-sources.md` + `presets/government-redhead.json` |

若宿主另装了外部 `document-skills:docx` 技能，可在需要 TOC、修订、批注等复杂功能时改用它；**未安装时不要尝试读取其 `references/` 路径**，直接按本文件与脚本走即可。

### 十二、LibreOffice 转 PDF

```bash
soffice --headless --norestore --nologo \
  --convert-to pdf \
  --outdir <output_dir> \
  <input.docx>
```

- LibreOffice 输出文件名 = 原文件名 + .pdf
- `convert_pdf.py` 自动重命名到目标路径
- LibreOffice 缺失时提示用户安装（见 `convert_pdf.py` 的安装指引）

### 十三、备选方案

LibreOffice 不可用时：
1. 用 Word 打开 .docx 后另存为 PDF（手动）
2. 安装 docx2pdf（`pip install docx2pdf`，需本机装 Word）
3. 在线转换（注意隐私，不推荐敏感公告）
