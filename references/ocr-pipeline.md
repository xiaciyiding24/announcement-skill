# OCR 解析与压缩包批量导入

分支 C 上传解析入库、分支 F 压缩包批量导入的技术细节。所有 OCR/PDF 解析用**系统 Python 3.11**（路径由 setup.sh 检测，或通过环境变量 `ANNOUNCEMENT_SYS_PY311` 指定），因默认 python 缺 fitz/paddleocr。

## 一、统一入口分流

```
用户输入 -> 类型探测
 ├─ .pdf 文件 -> PDF 流程 (2.)
 ├─ 图片(.png/.jpg/.jpeg/.webp/.bmp/.tiff) -> 图片 OCR 流程 (3.)
 ├─ URL(http/https) -> 链接流程 (4.)
 └─ 其他/未知 -> 询问用户或当文本处理
```

## 二、PDF 解析流程

### 2.1 引擎选择
- **PyMuPDF (fitz)** 1.28.0：文本层抽取 + 页面渲染 + 图像提取（主引擎）
- **pdfplumber** 0.11.10：表格抽取（辅助）
- **PaddleOCR** 3.6.0：扫描页 OCR（中文主力）
- **GPT-4o vision**：可选云端增强，仅用户显式同意并配置 `OPENAI_API_KEY` 时用于复杂排版/印章/手写；默认不调用

### 2.2 流程
```
fitz.open(pdf)
  ├─ 遍历每页
  │   ├─ page.get_text("text")  # 文本层
  │   ├─ 文本 < 50 字符? -> 扫描页
  │   │   ├─ page.get_pixmap(dpi=300) -> PNG
  │   │   └─ PaddleOCR(use_angle_cls=True, lang="ch").ocr(img, cls=True)
  │   │       ├─ 按 bbox y0 升序、x0 升序排序
  │   │       └─ conf < 0.6 丢弃
  │   └─ pdfplumber.open(pdf); page.extract_tables()  # 表格
  ├─ doc.metadata  # 元信息（标题/作者/创建时间）
  └─ 正则提取公告编号/证券代码/日期
```

### 2.3 输出 schema
```json
{
  "文件名": "xxx.pdf",
  "页数": 10,
  "解析方式": "text|ocr|mixed",
  "正文markdown": "...",
  "表格": [{"columns": [...], "rows": [...]}],
  "元信息": {"title": "...", "author": "...", "creationDate": "..."},
  "公告编号": "2024-001",
  "证券代码": "600519",
  "发布日期": "2024-03-28",
  "置信度": 0.92,
  "临时图路径": ["page_3.png", "page_5.png"]
}
```

### 2.4 大文件处理
- > 50 页：分批，每批 20 页，批间释放内存
- 临时图用后清理（除非用户要保留）

## 三、图片 OCR 流程

### 3.1 引擎
- **PaddleOCR**（中文首选）：`PaddleOCR(use_angle_cls=True, lang="ch")`
- **GPT-4o vision**（显式可选增强，不自动启用）：复杂排版/印章/手写

### 3.2 流程
```
PIL.open(img) 校验（格式/尺寸）
  ├─ 过小 (<100px) -> 报错
  ├─ PaddleOCR.ocr(img, cls=True)
  │   ├─ 返回 [{text, conf, bbox}]
  │   ├─ conf < 0.6 丢弃
  │   ├─ 按 bbox y0 升序、x0 升序排序
  │   └─ 拼接正文
  └─ (可选) GPT-4o vision 兜底
      ├─ 图片 base64 编码
      ├─ POST gpt-4o, prompt="输出公告结构化 markdown，保留表格"
      └─ 仅发图片，不发元数据
```

### 3.3 多图处理
- 按用户给定顺序拼接
- 每张图独立 OCR 后合并正文

## 四、链接解析流程（降级链）

```
URL
 ├─ 检查 robots.txt (crawler-sources.md)
 ├─ 1. opencli web read <url>  (若装了 opencli)
 │    └─ 直接拿可读 markdown
 ├─ 2. requests + bs4 静态抽取 (crawl_announcement.py)
 │    ├─ 带真实 UA + Accept-Language: zh-CN
 │    ├─ r.encoding = r.apparent_encoding (GBK 用 gb18030)
 │    └─ extract_article + JSON-LD + meta
 ├─ 3. control-browser 渲染 (JS 渲染页)
 │    ├─ tab.goto(url)
 │    └─ tab.playwright.evaluate(() => document.body.innerText)
 ├─ 4. kimi-webbridge (需登录态)
 │    ├─ navigate -> snapshot
 │    └─ 或 save_as_pdf -> 走 PDF 流程
 └─ 5. 反爬拦截即停
      └─ 引导用户上传 PDF
```

若 URL 指向 PDF（.pdf 结尾或 Content-Type=application/pdf）：下载后走流程 2。

## 五、置信度标注

| 解析方式 | 置信度 |
|---------|--------|
| PDF 文本层抽取 | 0.95（高） |
| PaddleOCR 单页平均 conf | 0.6-0.9 |
| GPT-4o vision | 标"AI重构"（不评分数） |
| 静态爬虫正文 | 0.8（视页面结构） |
| 浏览器渲染 innerText | 0.85 |

低置信度（<0.6）页面提示用户复核。

## 六、环境依赖

| 依赖 | 版本 | 用途 | 所在 Python |
|------|------|------|------------|
| PyMuPDF (fitz) | 1.28.0 | PDF 文本+渲染+图像 | 系统 Python 3.11 |
| pdfplumber | 0.11.10 | PDF 表格 | 两个都有 |
| paddleocr | 3.6.0 | 中文 OCR | 系统 Python 3.11 |
| pytesseract | - | 英文 OCR（无 chi_sim） | 系统 Python 3.11 |
| playwright | - | 浏览器自动化兜底 | 系统 Python 3.11 |
| openai | 可选 | 仅显式启用 GPT-4o vision 时安装 |
| PIL (Pillow) | - | 图像处理 | 两个都有 |
| requests | - | 静态爬虫 | 默认 python |
| beautifulsoup4 | - | HTML 解析 | 默认 python |
| lxml | - | HTML 解析器 | 默认 python |

## 七、Tesseract 限制

- 路径：`C:\Program Files\Tesseract-OCR\tesseract.exe`（v5.4.0）
- 语言包：仅 `eng` + `osd`，**无 chi_sim**
- **不用于中文 OCR**，中文统一用 PaddleOCR
- 仅适合英文/数字密集的表格（如财务数据表）
- 若需中文 tesseract：下载 `chi_sim.traineddata` 放入 `C:\Program Files\Tesseract-OCR\tessdata\`

## 八、PaddleOCR 首次使用

- 首次 `import paddleocr` 会触发模型下载（约 100MB，较慢）
- setup.sh 静默触发预下载：`PaddleOCR().ocr(小图)`
- 模型存放在 `~/.paddleocr/`

## 九、可选 GPT-4o vision 增强的合规

- 默认不启用、不检查 Key，也不安装 `openai` SDK；本地 PaddleOCR 是标准路径
- 仅当用户明确指定 `--gpt-fallback` 时才检查 `OPENAI_API_KEY`
- 仅发图片 base64，不发文件名/路径/用户信息
- prompt 不含用户隐私
- 见 `crawler-sources.md`「合规要求」第八节


> 本文合并了同主题的旧文档，相关分节见下方。

---

## ZIP 批量上传解析入库

分支 F：用户给一个 ZIP 压缩包 -> 解压 -> 按类型批量解析 -> 自动分类 -> SQLite 入库（去重）-> 可选生成模板候选。

适用场景：用户手头已有一批公告文件（历史公告存档、对方发来的资料包），不想逐个走分支 C 上传，一次性批量入库。

### 一、全流程

```
用户给 ZIP 文件
        │
        ▼
   解压 ZIP（cp437→gbk 修中文乱码 / 防 zip slip / 跳过 __MACOSX）
        │
        ▼
   按扩展名分发解析（pdf/图片/docx/txt/md/html，其余跳过）
        │
        ▼
   自动分类（标题+正文关键词）+ 机构类型推断
        │
        ▼
   入库 SQLite（url_hash / content_hash 去重，重复只更新）
        │
        ▼
   用户确认（_classification.json）
        │
        ▼
   生成模板候选（--learn-templates，每类取最优样本）
        │
        ▼
   用户确认后 manage_library.py add 导入主模板库
```

### 二、命令行接口

```bash
python scripts/batch_import_zip.py import --zip <路径> \
    [--institution <机构名>] [--max N] [--learn-templates] [--output <报告.json>]
```

| 参数 | 说明 |
|------|------|
| `--zip` | 必填，ZIP 文件路径 |
| `--institution` | 机构名称（可选；不指定则按内容自动推断机构类型） |
| `--max N` | 最多处理的文件数（0=不限，可用于先试跑小样本） |
| `--learn-templates` | 解析入库后按分类生成模板候选 |
| `--output` | 把汇总报告写成 JSON 文件 |

### 三、支持的文件类型矩阵

| 扩展名 | 解析方式 | 置信度 | 说明 |
|--------|----------|--------|------|
| `.pdf` | 系统 Python 3.11 跑 `parse_pdf.py`（fitz 提取文本/表格） | 0.7-0.95 | 走分支 C 同款 PDF 流水线 |
| `.png/.jpg/.jpeg/.webp/.bmp/.tiff/.tif` | 系统 Python 3.11 跑 `ocr_image.py`（PaddleOCR） | OCR 实测值 | 中文 OCR 统一 PaddleOCR |
| `.docx` | 默认 python 内联 python-docx 抽取段落与表格 | 0.95 | 表格转 markdown 行 |
| `.txt/.md` | 直接读取（utf-8，失败回退 gbk） | 1.0 | 首行非空行作标题 |
| `.htm/.html` | `crawl_announcement.extract_content()`（BeautifulSoup） | 0.9 | 走分支 C 链接流程同款抽取 |
| 其余（如 `.xlsx/.zip/.xyz`） | 不解析，计入"跳过"清单 | - | 报告中列明原因 |

解压阶段的特殊处理：
- **中文乱码修复**：Windows 资源管理器压的 zip 文件名按 cp437 解码会变乱码，自动 cp437→gbk 重解码（`fix_zip_name`）。
- **防 zip slip**：解压目标路径必须落在批次目录内，越界条目跳过并告警。
- **跳过项**：`__MACOSX/`、`__pycache__/`、`.` 开头的目录/文件、目录项一律跳过。

### 四、批次目录与分类确认

每次导入生成独立批次目录：

```
library/crawled/<zip文件名>-<YYYYMMDD>/
├── <解压出的原始文件>          # 保留 zip 内目录结构
├── templates/                  # --learn-templates 时生成
│   ├── annual-report.json
│   └── dividend.json
└── _classification.json        # 分类结果（待用户确认）
```

`_classification.json` 含每条记录的：文件名/标题/分类/分类名/机构类型/record_id/状态（新增或去重跳过），以及失败与跳过清单。导入完成后必须把分类分布和该文件路径展示给用户确认。

### 五、失败 / 跳过处理

- **跳过**（不计失败）：扩展名不支持（报"不支持的文件类型: .xxx（二进制文件不支持上传）"）；``__pycache__/`` 目录在解压阶段即跳过。
- **失败**：解析过程抛异常（如 PDF 损坏、OCR 子进程超时/报错），记录文件名+原因，继续处理其余文件。
- 失败数 > 0 不影响成功项入库，命令仍以退出码 0 结束；汇总报告中"失败"段逐条列出。

### 六、去重逻辑

入库走 `manage_library.add_crawled_record` 的既有去重：
- 有 URL：按 `url_hash` 查重；无 URL（zip 导入常态）：`url_hash` 退化为 `content_hash`。
- 命中已有记录：**更新而非新增**，报告计入"去重跳过"（`db_dup_count`），重复导入同一 zip 不会产生重复记录。
- 未命中：新增，报告计入 `db_new_count` 并列出 record_id。

### 七、模板候选确认与导入

`--learn-templates` 时按分类分组，每组取**置信度最高**（并列取正文最长）的样本，用 `_build_template_from_item` 生成模板候选，写入 `<批次目录>/templates/<分类>.json` 并打印字段数。

**模板候选不会自动进入主模板库**。确认流程：

1. 把候选列表（分类名 + 字段数 + 文件路径）展示给用户
2. 用户确认要导入的模板后逐个执行：
   ```bash
   python scripts/manage_library.py add --file <批次目录>/templates/<分类>.json
   ```
3. 导入后即可在分支 A 中按 template_id 选用

### 八、与其他分支的关系

- **vs 分支 C**：C 是单文件/单链接上传，F 是 ZIP 批量；两者共用同一套解析脚本、统一 schema 与去重入库逻辑。
- **vs 分支 B**：B 从网上搜索单条公告，F 处理用户本地已有的批量文件；B 找到的公告也可以攒成 zip 走 F 批量入库。
- **vs 分支 E**：E 是主动爬取某机构的线上公告（发现+爬取+分类+模板四阶段），F 没有"发现/爬取"，只做本地文件的解析+分类+入库+模板；两者分类器与模板生成逻辑一致。
- **串行组合**：F 入库并生成模板后可走 A 生成新公告（"先把我这批历史公告入库学模板，再按模板写一份新的"）；F 解析失败的 PDF/图片可单独走 C 重试；F 产出的定稿公告走 A 时可再过内容审核（见 `references/audit-rules.md`）。
