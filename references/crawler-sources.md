# 公告源、批量爬取与合规

各公告源的 URL 结构、API 接口、反爬情况与降级链（分支 B 搜索扩充库）；批量机构爬取流程（分支 E）；以及爬虫/OCR 的合规边界。

## 降级链总览（免 Key 优先）

```
用户输入（关键词 / 证券代码 / URL）
  1. cninfo 静态 API（免 Key，默认）
  2. opencli 公开源（免 Key，需本地安装）
  3. control-browser / kimi-webbridge（本地增强）
  4. mx-search（仅配置 MX_APIKEY 时作为可选增强）
        │
        ▼
   解析入库（走分支 C）
```

每步失败自动降级，未配置任何 Key 时核心搜索仍可运行；遵守 `crawler-sources.md`。

## 免 Key 源: opencli（第二顺位）

**前提**：已装 opencli（`npm install -g @jackwener/opencli`，Node≥21）

### eastmoney announcement 适配器
```bash
opencli eastmoney announcement -q "<关键词>" -f json --limit 10
```
- 直接返回结构化公告列表（标题/日期/URL）
- 无需 API key
- 适合模糊搜索

### web read（通用网页读取）
```bash
opencli web read "<url>" -f json
```
- 把任意 URL 转成可读 markdown
- 适合已知公告详情页 URL
- PUBLIC 策略，免登录

### 其他适配器
- `opencli sinafinance` - 新浪财经
- `opencli ths` - 同花顺
- `opencli gov-policy` - 政府政策
- `opencli gov-law` - 政府法规

## 可选增强源: mx-search API（需 MX_APIKEY）

**前提**：环境变量 `MX_APIKEY` 已设置

### 接口
- URL: `POST https://mkapi2.dfcfs.com/finskillshub/api/claw/news-search`
- Header: `apikey: $MX_APIKEY`
- Body: `{"query": "<关键词>", "informationType": "ANNOUNCEMENT", "pageSize": 10}`
- 返回含公告列表（标题/URL/日期/摘要）

### 调用方式
- 直接调 `scripts/search_announcement.py --source mxsearch --query "<关键词>"`
- 或通过 `Path.home()/.zcode/skills/mx-search/mx_search.py` 自动探测（由 `search_announcement.py` 内置逻辑查找，可用 `MX_SEARCH_SCRIPT` 环境变量覆盖）

### 优势
- `informationType=ANNOUNCEMENT` 直接过滤公告
- 支持自然语言查询（如"贵州茅台分红派息实施公告"）

## 默认源: cninfo 静态 API（无需 Key）

### 列表查询
- URL: `POST http://www.cninfo.com.cn/new/hisAnnouncement/query`
- Header: `User-Agent` + `Referer: http://www.cninfo.com.cn/` + `X-Requested-With: XMLHttpRequest`
- Body (form-data):
  ```json
  {
    "pageNum": 1, "pageSize": 10,
    "column": "szse", "tabName": "fulltext",
    "stock": "<证券代码>", "searchkey": "<关键词>",
    "category": "category_ndbg_szsh;",
    "plate": "sz", "seDate": "",
    "isHLtitle": "true"
  }
  ```
- 返回 `announcements[]` 含 `announcementTitle/announcementTime/adjunctUrl/announcementId/secCode/secName`

### PDF 直链
- `http://static.cninfo.com.cn/{adjunctUrl}`（CDN，免登录直接下）

### 详情页
- `http://www.cninfo.com.cn/new/disclosure/detail?stockCode=XXX&announcementId=YYY`

### category 映射

`search_announcement.py --category` 接受**友好名**（下表第一列），脚本内部 `cat_map` 再映射为 cninfo API 的原始代码（第二列）。原始代码是 cninfo API 内部值，不能直接传给 `--category`。

| --category 友好名 | cninfo 原始代码 | 公告类型 |
|------------------|----------------|---------|
| `annual_report` | `category_ndbg_szsh;` | 年报 |
| `interim_report` | `category_bndbg_szsh;` | 半年报 |
| `quarterly_report` | `category_jdbg_szsh;` | 季报 |
| `performance_forecast` | `category_yjyg_szsh;` | 业绩预告 |
| `board_resolution` | `category_dsjy_szsh;` | 董事会决议 |
| `shareholders_meeting` | `category_gddh_szsh;` | 股东大会 |
| `dividend` | `category_fhpsz_szsh;` | 分红派息 |
| `major_asset_restructuring` | `category_zczb_szsh;` | 重大资产重组 |

### 反爬
- 中等：查 Referer/UA，无验证码但有限频
- 保持 1 rps、复用 session

## 本地增强源: 浏览器渲染（强反爬站点）

### 4a. control-browser（公开页）
```javascript
// 用 browser-use:control-browser skill
const tab = await browser.tabs.new();
await tab.goto(url);
const snap = await tab.playwright.domSnapshot();  // ARIA 树
const text = await tab.playwright.evaluate(() => document.body.innerText);
```
- 适合 SSE/SZSE/CSRC 渲染抓取
- 主 agent 专用

### 4b. kimi-webbridge（需登录态）
```
POST http://127.0.0.1:10086/navigate {"url": "<公告URL>"}
POST http://127.0.0.1:10086/snapshot   // 读取正文
POST http://127.0.0.1:10086/save_as_pdf // 固化成 PDF
```
- 适合银行/券商官网（需登录）
- Windows 用临时文件 + `curl.exe --data-binary` 传中文
- 固化 PDF 后走分支 C 的 PDF 解析

## 其他源

### 港交所 HKEX
- URL: `https://www.hkexnews.hk/`
- 列表 API: `https://www1.hkexnews.hk/search/titlesearch.xhtml`
- 反爬低，静态可取

### SEC EDGAR（中概股 20-F）
- URL: `https://www.sec.gov/cgi-bin/browse-edgar`
- 反爬低，静态可取
- 需 UA 含邮箱（SEC 要求）

### 全国中小企业股份转让系统（新三板 NEEQ）
- URL: `http://www.neeq.com.cn/disclosure/announcement.html`
- API: `http://www.neeq.com.cn/disclosure/announcement?stock=XXX&page=Y`（JSON）
- 反爬中等

### 银行间市场交易商协会（NAFMII）
- URL: `http://www.nafmii.org.cn/`
- 城投债/中票/短融公告
- 反爬中等

## 失败兜底

所有源都失败时：
1. 提示用户"未能在网上找到该公告"
2. 引导用户走分支 C 上传 PDF/图片/链接
3. 或让用户描述公告格式，用通用公告模板临时生成


> 本文合并了同主题的旧文档，相关分节见下方。

---

## 合规要求

爬虫、浏览器抓取、OCR 解析的合规边界。本 skill 严格遵守以下规则。

### 一、robots.txt

- **强制检查**：`scripts/crawl_announcement.py` 的 `check_robots()` 函数在抓取前检查 robots.txt
- 禁止抓取的路径不访问
- robots.txt 获取失败时视为允许（保守起见可改为禁止，但常见站点无 robots.txt 时允许）
- 参考：`web-data-collector` skill 的 `allowed()` 函数实现

### 二、反爬处理原则

#### 允许的做法
- 设置真实 User-Agent（模拟浏览器）
- 设置 Referer（如 cninfo 需要 `Referer: http://www.cninfo.com.cn/`）
- 设置 `Accept-Language: zh-CN`
- 限频 1 rps（每秒最多 1 个请求）
- 重试 2 次（带退避）
- 使用已登录浏览器（kimi-webbridge 真实 Chrome 登录态）访问需登录的站点
- 修中文编码（`r.encoding = r.apparent_encoding`，GBK 用 gb18030）

#### 禁止的做法
- ❌ 绕过验证码（CAPTCHA）
- ❌ 伪造浏览器指纹（如修改 canvas 指纹、WebGL 指纹）
- ❌ 使用代理池规避 IP 封禁
- ❌ 高频请求（超过 1 rps）
- ❌ 抓取 robots.txt 禁止的路径
- ❌ 抓取需付费/授权才能访问的内容

#### 遇反爬拦截的处理
- HTTP 403/429：停止，提示用户"该站点反爬，建议：1) 上传 PDF 走分支 C；2) 用已登录浏览器（kimi-webbridge）"
- 验证码：停止，提示用户"遇验证码，不绕过。建议手动在浏览器打开页面，下载 PDF 后走分支 C"
- WAF（如 CSRC、银行官网）：停止，引导用户上传 PDF

### 三、登录态使用边界

kimi-webbridge 控制用户真实 Chrome 登录态，使用时：
- ✅ 允许：访问用户已登录的站点（如券商官网、银行内网公告）
- ✅ 允许：用 `save_as_pdf` 把公告网页固化成 PDF
- ❌ 禁止：代用户执行写操作（如发帖、提交表单、转账）
- ❌ 禁止：读取用户私人数据（如账户余额、个人信息）用于非公告目的
- ⚠️ 注意：仅读取公告页面的公开内容，不触碰其他页面

### 四、数据使用边界

#### 允许
- 解析后的公告内容用于生成同类公告模板（学习格式，不照抄原文）
- 用户上传的公告仅用于本机解析，不上传到任何第三方服务
- 入库的公告原文存档在本地 `library/crawled/`

#### 禁止
- ❌ 将爬取的公告内容用于商业转售
- ❌ 将用户上传的公告发送到外部 API（除 GPT-4o vision 兜底 OCR，且仅发图片不含元数据）
- ❌ 大规模爬取并存储完整公告库（仅按需抓取单条样本）

### 五、各站点反爬情况与建议策略

| 站点 | URL | 反爬强度 | 建议策略 |
|------|-----|---------|---------|
| 巨潮资讯网 cninfo | cninfo.com.cn | 中（查 Referer/UA） | 静态爬虫（`search_announcement.py --source cninfo`） |
| 上交所 SSE | sse.com.cn | 较强（Akamai） | control-browser 渲染，失败则引导上传 |
| 深交所 SZSE | szse.cn | 中（间歇 403） | control-browser 渲染 |
| 北交所 BSE | bse.cn | 中 | control-browser 渲染 |
| 新三板 NEEQ | neeq.com.cn | 中 | 静态 API（返回 JSON） |
| 证监会 CSRC | csrc.gov.cn | 强（WAF） | 引导用户上传 PDF |
| 银行官网 | 各银行 | 强（WAF+JS） | kimi-webbridge 登录态，或引导上传 |
| 券商官网 | 各券商 | 中-强 | kimi-webbridge 登录态 |
| 基金公司官网 | 各基金 | 中 | cninfo 优先（基金公告多同步到 cninfo） |
| 港交所 HKEX | hkexnews.hk | 低 | 静态爬虫 |
| SEC EDGAR | sec.gov | 低 | 静态爬虫（中概股 20-F） |

### 六、限频与重试

- 默认限频：1 rps（每次请求间隔 1 秒）
- 重试：最多 2 次，退避 2 秒、4 秒
- 超时：20 秒
- 大批量抓取时分批，每批 10 条，批间间隔 5 秒

### 七、用户告知义务

首次爬取某站点时，向用户说明：
- "即将从 <站点> 抓取公告，该站点反爬强度：<低/中/强>"
- "已检查 robots.txt：允许/禁止"
- "若遇反爬拦截，将停止并引导您上传 PDF"

### 八、GPT-4o vision 兜底的隐私

OCR 兜底用 GPT-4o vision 时：
- 仅发送图片本身（base64）
- 不发送文件名、文件路径、用户信息等元数据
- prompt 不含用户隐私
- 需用户确认（"OCR 置信度低，是否用 GPT-4o vision 兜底？会发送图片到 OpenAI"）

---

## 批量机构公告爬取

分支 E：指定机构 -> 双源爬取全部公告 -> 自动分类 -> 生成模板 -> 分类存储。

### 一、全流程

```
用户指定机构（证券代码/URL/名称）
        │
   ┌────┴─────┐
   ▼          ▼
[cninfo]   [官网]
API 查询    爬取列表
   │          │
   └────┬─────┘
        ▼
   去重合并（URL hash）
        │
        ▼
   批量下载（PDF/网页正文）
        │
        ▼
   自动分类（标题关键词 + 内容结构）
        │
        ▼
   用户确认分类（_classification.json）
        │
        ▼
   生成模板（每类取最优样本）
        │
        ▼
   分类存储 + 入库供使用
```

### 二、命令行接口

```bash
# 全流程（推荐）
python scripts/batch_crawl_institution.py full --stock 600519 --max 100 --classify-by type
python scripts/batch_crawl_institution.py full --url <公告列表URL> --institution "机构名" --max 50 --classify-by type

# 分步执行
python scripts/batch_crawl_institution.py discover --stock 600519 --max 100
python scripts/batch_crawl_institution.py crawl --stock 600519 --max 50
python scripts/batch_crawl_institution.py classify --stock 600519 --classify-by type
python scripts/batch_crawl_institution.py generate-templates --stock 600519
```

### 三、双源策略

#### 源 1: cninfo（巨潮资讯网）
- **适用**：A股上市公司、部分券商/基金
- **接口**：`POST http://www.cninfo.com.cn/new/hisAnnouncement/query`（JSON API）
- **优势**：结构化数据，PDF 直链下载，支持按证券代码查全部公告
- **限频**：1 rps，带 Referer/UA
- **分页**：自动翻页，每页 50 条

#### 源 2: 机构官网
- **适用**：非上市机构、银行、政府、高校等
- **方式**：爬取公告列表页，提取链接
- **选择器**：通用公告链接选择器（`a[href*='announcement']`, `.notice-list a` 等）
- **反爬**：遵守 robots.txt，遇 403/验证码即停

#### 去重
- 按 URL hash 去重（cninfo 和官网可能重叠）
- 同标题也去重

### 四、分类规则

#### 按公告类型分类（`--classify-by type`）

基于标题关键词匹配 30+ 个分类：

| 分类 | 关键词 |
|------|--------|
| annual-report | 年度报告、年报 |
| interim-report | 半年度报告、半年报 |
| quarterly-report | 季度报告、季报 |
| board-resolution | 董事会决议 |
| shareholders-meeting | 股东大会 |
| dividend | 分红、派息、送股 |
| major-asset-restructuring | 重大资产重组 |
| related-party-transaction | 关联交易 |
| executive-change | 高管、辞职、聘任 |
| ... | ... |

未匹配的归入 `other`。

#### 按日期分类（`--classify-by date`）
按公告发布年份分目录（2024/2023/...）。

#### 按主题分类（`--classify-by topic`）
归入 6 个主题大类：财务类/治理类/交易类/融资类/评级类/其他。

### 五、存储结构

```
library/crawled/<机构>/
├── _discovered.json          # 发现阶段结果（公告列表）
├── _meta.json                # 元信息（爬取时间/数量/分类统计）
├── _classification.json      # 分类结果（待用户确认）
├── raw/                      # 原始公告文件
│   ├── <hash>.pdf            # 公告 PDF
│   └── <hash>.json           # 解析结果（标题/URL/日期/正文/分类）
└── templates/                # 自动生成的模板
    ├── annual-report.json    # 年报模板
    ├── dividend.json         # 分红模板
    └── ...
```

### 六、用户确认流程

1. 自动分类后，`_classification.json` 包含全部分类结果
2. 展示给用户查看：
   ```
   分类结果：
     年度报告: 5 条
     分红派息: 3 条
     董事会决议: 8 条
     其他: 2 条
   ```
3. 用户可调整分类（修改 `_classification.json` 中 items 的 classified_as）
4. 确认后运行 `generate-templates` 生成模板

### 七、模板生成

- 每个分类取**内容最丰富**的一份公告作为样本
- 提取标题/日期/正文字段
- 从正文提取章节结构（"一、二、三"或"第X节"模式）
- 从正文提取字段（"字段名：值"模式）
- 推断机构类型和风格预设
- 生成模板 JSON 存入 `templates/` 目录
- 模板 ID 格式：`learned-<机构>-<分类>`（批量爬取生成的模板）

注意学习模板 ID 有两种来源两种格式：
- **batch 生成**（`batch_crawl_institution.py generate-templates`）：`learned-<机构>-<分类>`
- **learn-template**（`learning_engine.py learn-template`，分支 C 上传解析后学习）：`learned-<md5前8位>`，如 `learned-f20bd775`

### 八、导入主模板库

生成的模板可导入主模板库供分支 A 使用：

```bash
# 查看生成的模板
ls library/crawled/<机构>/templates/

# 导入到主模板库（复制到 templates/ 根目录）
# 或通过 learning_engine.py apply 入库
python scripts/learning_engine.py apply --id <suggestion_id>
```

### 九、合规

- 遵守 robots.txt（见本文「合规要求」）
- 限频 1 rps
- 遇反爬拦截（403/验证码/WAF）即停
- 不绕过任何验证码
- 仅爬取公开公告，不触碰需登录内容
- 爬取的公告仅用于本地模板生成，不用于商业转售

### 十、使用场景

| 场景 | 推荐 |
|------|------|
| 某上市公司全部公告 | `--stock <代码>`（cninfo 最可靠） |
| 某银行/券商官网公告 | `--url <公告列表URL>` |
| 某政府机构公告 | `--url <公告列表URL>` + `--classify-by type` |
| 按年份归档 | `--classify-by date` |
| 按主题归档 | `--classify-by topic` |
