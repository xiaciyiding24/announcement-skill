# 字体、字号与风格预设

本 skill 依赖系统字体，由 `scripts/font_registry.py` 检测可用字体并自动回退。本文件定义字体清单、字号表、配置 schema、回退链，以及三套风格预设的选型指引。

## 一、中文字体清单

### 核心字体（公告必备）
| 字体名 | Windows 注册名 | 用途 | 回退链 |
|--------|---------------|------|--------|
| 宋体 | SimSun | 上市公司规范披露正文 | -> STSong -> NSimSun |
| 黑体 | SimHei | 标题/小标题 | -> Microsoft YaHei Bold -> SimSun Bold |
| 仿宋 | FangSong | 政务公文正文 | -> STFangsong ->仿宋 GB2312 -> SimSun |
| 楷体 | KaiTi | 政务公文二级标题 | -> STKaiti -> 楷体 GB2312 -> SimSun |
| 微软雅黑 | Microsoft YaHei | 商业简洁风格正文/标题 | -> SimHei -> SimSun |

### 红头公文专用
| 字体名 | 用途 | 回退链 |
|--------|------|--------|
| 方正小标宋简体 STXiaoBiaoSong | 红头标题 | -> FZXiaoBiaoSong-S13 -> 方正小标宋_GBK -> SimSun Bold |
| 方正仿宋简体 FZFangSong | 公文正文（部分版本） | -> FangSong -> STFangsong |

### 辅助字体
| 字体名 | 用途 | 回退链 |
|--------|------|--------|
| 华文中宋 STZhongsong | 副标题 | -> SimSun |
| 华文楷体 STKaiti | 引用/注释 | -> KaiTi |
| 华文行楷 STXingkai | 装饰性标题 | -> KaiTi |
| 幼圆 YouYuan | 特殊场景 | -> SimSun |
| 隶书 LiSu | 特殊场景 | -> SimHei |

## 二、西文字体清单

| 字体名 | 用途 | 回退链 |
|--------|------|--------|
| Times New Roman | 上市公司规范披露西文 | -> Cambria -> Georgia |
| Arial | 商业简洁西文 | -> Calibri |
| Calibri | 现代风格西文 | -> Arial |
| Cambria | 学术风格西文 | -> Times New Roman |
| Georgia | 衬线西文 | -> Times New Roman |
| Garamond | 古典风格西文 | -> Times New Roman |

## 三、中文字号表（半磅值映射）

docx-js 中 `size` 字段用**半磅值**（half-points），即 `size: 24` = 12pt。

| 字号 | pt 值 | 半磅值 | 用途 |
|------|-------|--------|------|
| 初号 | 42 | 84 | 大标题/封面 |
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
| 小五 | 9 | 18 | 页眉页脚/脚注 |
| 六号 | 7.5 | 15 | 极小字 |

## 四、字体配置 Schema

每个文字元素配置对象（用于模板 JSON 的 `fonts` 字段或风格预设 JSON）：

```json
{
  "font": {
    "cn": "SimSun",
    "en": "Times New Roman"
  },
  "size": 24,
  "bold": false,
  "italic": false,
  "underline": false,
  "color": "000000",
  "align": "left",
  "indent": 480,
  "lineSpacing": 312,
  "spaceBefore": 0,
  "spaceAfter": 0
}
```

字段说明：
- `font.cn` / `font.en`：中英文字体名（用注册名，font_registry.py 解析为系统实际字体）
- `size`：半磅值（见字号表）
- `color`：HEX 颜色（不带 #），政务红头用 `FF0000`，正式文档默认 `000000`
- `align`：`left` / `center` / `right` / `justify`
- `indent`：首行缩进（twips），宋体2字符=480，雅黑2字符=420，仿宋2字符=640
- `lineSpacing`：行距（twips），1.3倍=312，公文固定28pt=560
- `spaceBefore` / `spaceAfter`：段前/段后间距（twips）

## 五、字体配置层级

模板 JSON 中字体配置分 3 层，后者覆盖前者：

1. **风格预设层**（`presets/*.json`）：定义整类文档的默认字体
2. **模板层**（`templates/<机构>-<类型>.json` 的 `fonts` 字段）：可 `inherits` 预设，也可局部覆盖
3. **元素层**（`structure.sections[].heading_font` / `body_font`）：单元素级覆盖——**预留扩展，暂未实现**（见 `references/dialogue-flow.md`，`_schema.json` 也未定义这两个属性）

示例（模板继承预设 + 局部覆盖）：
```json
{
  "fonts": {
    "inherits": "listed-disclosure",
    "title": {"size": 44},
    "table_header": {"bold": true, "color": "FFFFFF"}
  }
}
```

## 六、字体检测与回退

`scripts/font_registry.py` 启动时检测系统字体，对缺失字体按回退链替换。例如：

- 系统无 `FangSong` -> 自动替换为 `STFangsong`，若也没有 -> `SimSun`
- 系统无 `STXiaoBiaoSong` -> 替换为 `SimSun` 加粗（红头效果近似）
- 系统无 `Times New Roman` -> 替换为 `Cambria` 或 `Georgia`

回退结果写入 `fonts/font-registry.json`，模板生成时读该文件解析实际字体名。

## 七、双字体映射（中文+西文）

docx-js 的 `TextRun` 支持 `font: { ascii, eastAsia }` 双字体配置，西文字符用 `ascii` 字体，中文字符用 `eastAsia` 字体。本 skill 所有文字元素都采用双字体映射，确保中英混排时各自字体正确。

```javascript
new TextRun({
  text: "公司2024年度净利润 ¥1,234,567.89元",
  font: { ascii: "Times New Roman", eastAsia: "SimSun" },
  size: 24,
})
```

## 八、图表字体

docx 内嵌图表（柱状/折线/饼图等）由 Python 侧的 matplotlib 生成，中文字体需在生成图表的 Python 代码中显式设置（详见 `references/dialogue-flow.md` 的图表章节）：

```python
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
matplotlib.rcParams['axes.unicode_minus'] = False
```

font_registry.py 检测可用中文字体后，把首选字体写入图表生成配置。


> 本文合并了同主题的旧文档，相关分节见下方。

---

## 风格预设说明

3 套预设覆盖主流公告场景。每套预定义为 `presets/<名称>.json`，模板 JSON 通过 `fonts.inherits` 引用。用户也可在分支 A 第 4 步选自定义（覆盖预设任意字段）。

### 一、government-redhead（政务红头公文风格）

**适用**：政府规范性文件、人事任免、人大公告、国企红头文件、法院公告、司法公告、事业单位改制公告。

**特点**：
- 红头标题（机关名 + 文件名），方正小标宋简体，红色
- 发文字号居中
- 正文仿宋 GB2312，三号字（16pt），首行缩进 2 字符
- 一级标题黑体，二级标题楷体
- 固定行距 28pt
- 页边距：上 37mm，下 35mm，左 28mm，右 26mm（GB/T 9704-2012）

**字体配置**（详见 `presets/government-redhead.json`）：
```json
{
  "title":      {"font": {"cn": "STXiaoBiaoSong", "en": "STXiaoBiaoSong"}, "size": 72, "bold": true, "color": "FF0000", "align": "center"},
  "doc_number": {"font": {"cn": "FangSong", "en": "Times New Roman"}, "size": 32, "align": "center"},
  "h1":         {"font": {"cn": "SimHei", "en": "SimHei"}, "size": 32, "bold": true},
  "h2":         {"font": {"cn": "KaiTi", "en": "KaiTi"}, "size": 32, "bold": true},
  "body":       {"font": {"cn": "FangSong", "en": "Times New Roman"}, "size": 32, "indent": 640, "lineSpacing": 560},
  "table_header": {"font": {"cn": "SimHei", "en": "SimHei"}, "size": 24, "bold": true, "align": "center"},
  "table_cell":   {"font": {"cn": "FangSong", "en": "Times New Roman"}, "size": 21, "align": "center"},
  "page_margin": {"top": 2098, "bottom": 1985, "left": 1588, "right": 1474}
}
```

层级编号体系：一、 -> （一） -> 1. -> （1） -> ①

### 二、listed-disclosure（上市公司规范披露风格）

**适用**：上市公司所有公告（年报/季报/决议/重组/分红等）、城投债公告、券商公告、基金公告、公募 REITs 公告。

**特点**：
- 标题黑体小二号（18pt）居中
- 正文宋体小四号（12pt），首行缩进 2 字符
- 一级标题黑体四号，二级标题黑体小四
- 行距 1.3 倍
- 表格表头黑体加粗居中，单元格宋体五号
- 页边距：上下 2.54cm，左右 3.18cm（Word 默认）

**字体配置**（详见 `presets/listed-disclosure.json`）：
```json
{
  "title":        {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 36, "bold": true, "align": "center"},
  "subtitle":     {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 28, "bold": true, "align": "center"},
  "h1":           {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 28, "bold": true},
  "h2":           {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 24, "bold": true},
  "h3":           {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 24, "bold": true},
  "body":         {"font": {"cn": "SimSun", "en": "Times New Roman"}, "size": 24, "indent": 480, "lineSpacing": 312},
  "table_header": {"font": {"cn": "SimHei", "en": "Times New Roman"}, "size": 21, "bold": true, "align": "center"},
  "table_cell":   {"font": {"cn": "SimSun", "en": "Times New Roman"}, "size": 21, "align": "left"},
  "caption":      {"font": {"cn": "SimSun", "en": "Times New Roman"}, "size": 21, "italic": true, "align": "center"},
  "page_margin":  {"top": 1440, "bottom": 1440, "left": 1800, "right": 1800}
}
```

层级编号体系：一、 -> （一） -> 1. -> （1）

### 三、commercial-clean（商业简洁风格）

**适用**：民营企业公告、互联网大厂公告、专业服务机构公告、外资机构中文公告、商业通知。

**特点**：
- 标题微软雅黑小二号（18pt）加粗居中
- 正文微软雅黑小四号（12pt）
- 一级标题微软雅黑四号加粗
- 行距 1.5 倍
- 表格表头微软雅黑加粗带底纹
- 配色更现代，标题可用深蓝 `1F4E79`
- 页边距：上下 2.54cm，左右 2.54cm

**字体配置**（详见 `presets/commercial-clean.json`）：
```json
{
  "title":        {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 36, "bold": true, "color": "1F4E79", "align": "center"},
  "subtitle":     {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 28, "bold": true, "color": "1F4E79", "align": "center"},
  "h1":           {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 28, "bold": true, "color": "1F4E79"},
  "h2":           {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 24, "bold": true},
  "h3":           {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 24, "bold": true},
  "body":         {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 24, "indent": 420, "lineSpacing": 360},
  "table_header": {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 21, "bold": true, "align": "center", "bgColor": "1F4E79", "color": "FFFFFF"},
  "table_cell":   {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 21, "align": "left"},
  "caption":      {"font": {"cn": "Microsoft YaHei", "en": "Arial"}, "size": 21, "italic": true, "align": "center"},
  "page_margin":  {"top": 1440, "bottom": 1440, "left": 1440, "right": 1440}
}
```

层级编号体系：1. -> 1.1 -> 1.1.1 -> (1)

### 风格选择指引

| 场景 | 推荐预设 |
|------|---------|
| 政府/红头/规范性文件/司法 | government-redhead |
| 上市公司/城投/券商/基金/REITs | listed-disclosure |
| 民企/互联网/外资/专业机构 | commercial-clean |
| 银行（上市） | listed-disclosure |
| 银行（未上市/政策性） | government-redhead 或 commercial-clean |
| 高校（招生简章） | commercial-clean |
| 高校（红头文件） | government-redhead |
| 招投标 | listed-disclosure |
| 国企（红头） | government-redhead |
| 国企（市场化公告） | listed-disclosure |

用户未明确选时，按"机构类型 -> 默认预设"映射。自定义时用 AskUserQuestion 让用户逐项配置。

## 开源字体按需下载

为控制包体积，`fonts/` 不内置字体二进制文件。需要 Noto Sans SC / Noto Serif SC 时，在技能根目录运行：

```bash
python scripts/install_fonts.py --download
python scripts/install_fonts.py --install   # 可选：装到当前用户字体目录
```
