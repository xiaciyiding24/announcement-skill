#!/usr/bin/env node
// -*- coding: utf-8 -*-
/**
 * announcement-skill Word 文档生成主引擎
 *
 * 用 docx-js (npm `docx` 包) 生成公告 Word 文档。
 * 读取模板 JSON + 风格预设 JSON + font-registry.json，按用户数据生成 .docx。
 *
 * 用法:
 *   node generate_docx.js --template <template_id> --data <data.json> --output <output.docx> [--preset <preset_id>]
 *
 * 示例:
 *   node generate_docx.js --template listed-company-annual-report --data data.json --output annual_report.docx
 */
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
  PageOrientation, convertMillimetersToTwip, LevelFormat, Header, Footer,
  PageNumber, TabStopType, TabStopPosition, UnderlineType,
} = require("docx");

const SKILL_DIR = path.resolve(__dirname, "..");
const TEMPLATES_DIR = path.join(SKILL_DIR, "templates");
const PRESETS_DIR = path.join(SKILL_DIR, "presets");
const FONT_REGISTRY_PATH = path.join(SKILL_DIR, "fonts", "font-registry.json");

// ============================================================================
// 工具函数
// ============================================================================

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = { template: null, data: null, output: null, preset: null };
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--template" && args[i + 1]) opts.template = args[++i];
    else if (args[i] === "--data" && args[i + 1]) opts.data = args[++i];
    else if (args[i] === "--output" && args[i + 1]) opts.output = args[++i];
    else if (args[i] === "--preset" && args[i + 1]) opts.preset = args[++i];
  }
  if (!opts.template || !opts.data || !opts.output) {
    console.error("用法: node generate_docx.js --template <id> --data <data.json> --output <out.docx> [--preset <id>]");
    process.exit(1);
  }
  return opts;
}

function loadJson(p) {
  return JSON.parse(fs.readFileSync(p, "utf-8"));
}

function findTemplate(templateId) {
  // 快路径：按文件名直查 templates/<templateId>.json
  const candidate = path.join(TEMPLATES_DIR, templateId + ".json");
  if (fs.existsSync(candidate)) return loadJson(candidate);
  // 慢路径：递归扫描 templates/ 下所有 JSON，匹配内部 template_id 字段
  // （与 render_markdown_preview.py / render_html_preview.py 行为一致，
  //  兼容文件名与 template_id 不一致的学习模板）
  let scanned = 0;
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir)) {
      const full = path.join(dir, entry);
      const stat = fs.statSync(full);
      if (stat.isDirectory()) {
        const r = walk(full);
        if (r) return r;
      } else if (entry.endsWith(".json") && !entry.startsWith("_")) {
        scanned++;
        try {
          const tpl = loadJson(full);
          if (tpl && tpl.template_id === templateId) return tpl;
        } catch (e) {
          // 跳过无法解析的模板文件
        }
      }
    }
    return null;
  };
  const found = walk(TEMPLATES_DIR);
  if (found) return found;
  throw new Error(`模板未找到: ${templateId}（按文件名 + template_id 字段扫描了 ${scanned} 个文件）`);
}

function substituteVars(text, data) {
  if (!text) return "";
  // 条件块 ${var:+content}：var 有值且非空时保留 content（内层 ${var} 由下一步普通替换处理），
  // 否则整段移除。content 允许内层嵌套 ${var}，如 ${venue:+在 ${venue}}
  text = text.replace(/\$\{(\w+):\+((?:[^{}]|\$\{\w+\})*)\}/g, (match, varName, content) => {
    const val = data[varName];
    if (val === undefined || val === null || val === "") return "";
    return content;
  });
  // 默认值块 ${var:-content}：var 为空时回退 content
  text = text.replace(/\$\{(\w+):-((?:[^{}]|\$\{\w+\})*)\}/g, (match, varName, content) => {
    const val = data[varName];
    if (val === undefined || val === null || val === "" ||
        (Array.isArray(val) && val.length === 0)) return content;
    return typeof val === "object" ? JSON.stringify(val) : String(val);
  });
  return text.replace(/\$\{(\w+)\}/g, (match, key) => {
    const val = data[key];
    if (val === undefined || val === null) return match;
    if (typeof val === "object") return JSON.stringify(val);
    return String(val);
  });
}

// ============================================================================
// 字体解析
// ============================================================================

function loadFontRegistry() {
  if (!fs.existsSync(FONT_REGISTRY_PATH)) {
    console.warn(`[警告] font-registry.json 不存在，使用原始字体名。请先运行: python scripts/font_registry.py`);
    return null;
  }
  return loadJson(FONT_REGISTRY_PATH);
}

function resolveFontName(requested, registry) {
  if (!registry) return requested;
  const info = registry.fonts[requested];
  return info ? info.actual : requested;
}

function buildFontConfig(fontSpec, registry) {
  // fontSpec: {cn, en} -> 用 registry 解析实际字体名
  const cn = resolveFontName(fontSpec.cn || "SimSun", registry);
  const en = resolveFontName(fontSpec.en || "Times New Roman", registry);
  return { ascii: en, eastAsia: cn, hAnsi: en, cs: en };
}

// ============================================================================
// 风格合并
// ============================================================================

function loadPreset(presetId) {
  const p = path.join(PRESETS_DIR, presetId + ".json");
  if (!fs.existsSync(p)) {
    console.warn(`[警告] 预设 ${presetId} 不存在，用 listed-disclosure`);
    return loadJson(path.join(PRESETS_DIR, "listed-disclosure.json"));
  }
  return loadJson(p);
}

function mergeFonts(presetFonts, templateFonts) {
  // 模板 fonts 可继承预设并局部覆盖
  if (!templateFonts) return presetFonts || {};
  if (templateFonts.inherits) {
    const base = loadPreset(templateFonts.inherits).fonts || {};
    const merged = { ...base };
    for (const k of Object.keys(templateFonts)) {
      if (k === "inherits") continue;
      merged[k] = { ...(base[k] || {}), ...(templateFonts[k] || {}) };
    }
    return merged;
  }
  return templateFonts;
}

// ============================================================================
// 段落构建
// ============================================================================

function makeParagraph(text, fontSpec, registry, opts = {}) {
  const fontConfig = buildFontConfig(fontSpec.font || { cn: "SimSun", en: "Times New Roman" }, registry);
  const runs = String(text || "").split("\n").flatMap((line, i, arr) => {
    const r = [new TextRun({
      text: line,
      font: fontConfig,
      size: fontSpec.size || 24,
      bold: fontSpec.bold || false,
      italics: fontSpec.italic || false,
      color: fontSpec.color || "000000",
      underline: fontSpec.underline ? { type: UnderlineType.SINGLE } : undefined,
    })];
    if (i < arr.length - 1) r.push(new TextRun({ break: 1 }));
    return r;
  });

  const alignmentMap = {
    left: AlignmentType.LEFT,
    center: AlignmentType.CENTER,
    right: AlignmentType.RIGHT,
    justify: AlignmentType.JUSTIFIED,
  };

  return new Paragraph({
    children: runs,
    alignment: alignmentMap[fontSpec.align || "left"],
    indent: fontSpec.indent ? { firstLine: fontSpec.indent } : undefined,
    spacing: {
      line: fontSpec.lineSpacing || 312,
      lineRule: "auto",
      before: fontSpec.spaceBefore || 0,
      after: fontSpec.spaceAfter || 0,
    },
    ...opts,
  });
}

function makeHeading(text, level, fontSpec, registry) {
  const headingLevelMap = {
    H1: HeadingLevel.HEADING_1,
    H2: HeadingLevel.HEADING_2,
    H3: HeadingLevel.HEADING_3,
  };
  return makeParagraph(text, fontSpec, registry, {
    heading: headingLevelMap[level] || HeadingLevel.HEADING_2,
  });
}

// ============================================================================
// 表格构建
// ============================================================================

function makeTable(tableSpec, data, fonts, registry) {
  const headerFont = fonts.table_header || fonts.body || {};
  const cellFont = fonts.table_cell || fonts.body || {};
  const columns = tableSpec.columns || [];
  const rows = tableSpec.rows || [];

  // 表头行
  const headerRow = new TableRow({
    tableHeader: true,
    cantSplit: true,
    children: columns.map(col => new TableCell({
      width: { size: Math.floor(100 / columns.length), type: WidthType.PERCENTAGE },
      shading: headerFont.bgColor ? { type: ShadingType.CLEAR, fill: headerFont.bgColor, color: "auto" } : undefined,
      children: [makeParagraph(col, headerFont, registry)],
      margins: { top: 80, bottom: 80, left: 100, right: 100 },
    })),
  });

  // 数据行
  const dataRows = rows.map(row => {
    const cells = (Array.isArray(row) ? row : columns.map(c => row[c] || "")).map(cellText => {
      const text = substituteVars(String(cellText), data);
      return new TableCell({
        children: [makeParagraph(text, cellFont, registry)],
        margins: { top: 60, bottom: 60, left: 100, right: 100 },
      });
    });
    return new TableRow({ cantSplit: true, children: cells });
  });

  const borderStyle = { style: BorderStyle.SINGLE, size: 4, color: "808080" };
  return new Table({
    rows: [headerRow, ...dataRows],
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: {
      top: borderStyle, bottom: borderStyle, left: borderStyle, right: borderStyle,
      insideHorizontal: borderStyle, insideVertical: borderStyle,
    },
  });
}

// ============================================================================
// 章节递归构建
// ============================================================================

function buildSection(section, data, fonts, registry, level = 0) {
  const elements = [];
  const headingText = substituteVars(section.heading || "", data);
  const headingLevel = section.level || "H2";
  const headingFont = fonts[`h${headingLevel.charAt(1)}`] || fonts.h2 || fonts.body || {};
  elements.push(makeHeading(headingText, headingLevel, headingFont, registry));

  if (section.body) {
    const bodyText = substituteVars(section.body, data);
    elements.push(makeParagraph(bodyText, fonts.body || {}, registry));
  }

  if (section.table) {
    elements.push(makeTable(section.table, data, fonts, registry));
    if (section.table.caption) {
      elements.push(makeParagraph(substituteVars(section.table.caption, data), fonts.caption || fonts.body || {}, registry));
    }
  }

  // 图表占位（实际图表生成需调用 matplotlib，此处先放占位段落）
  if (section.chart) {
    const chartNote = `[图表: ${section.chart.type || "chart"} - ${section.chart.title || ""}]`;
    elements.push(makeParagraph(chartNote, fonts.caption || fonts.body || {}, registry));
    // TODO: 集成 matplotlib 生成 PNG 后嵌入
  }

  if (section.subsections) {
    for (const sub of section.subsections) {
      elements.push(...buildSection(sub, data, fonts, registry, level + 1));
    }
  }

  return elements;
}

// ============================================================================
// 文档构建主函数
// ============================================================================

function buildDocument(template, data, preset, registry) {
  const fonts = mergeFonts(preset.fonts, template.fonts);
  const structure = template.structure;
  const children = [];

  // 1. 披露头（上市公司专用）：模板层优先，缺失时回退到预设层
  const disclosureHeader = structure.disclosure_header || preset.disclosure_header || null;
  if (disclosureHeader && disclosureHeader.enabled) {
    const headerText = substituteVars(
      disclosureHeader.text_template ||
      "证券代码：${stock_code}    证券简称：${stock_abr}    公告编号：${announcement_no}",
      data
    );
    children.push(makeParagraph(headerText, fonts.disclosure_footer || fonts.body || {}, registry));
    children.push(new Paragraph({ children: [new TextRun({ text: "" })] })); // 空行
  }

  // 2. 红头（政务公文专用）
  if (preset.preset_id === "government-redhead" && structure.red_header) {
    const redHeaderText = substituteVars(structure.red_header.text || "${issuer}", data);
    children.push(makeParagraph(redHeaderText, fonts.red_header || fonts.title || {}, registry));
    // 红色分隔线
    children.push(new Paragraph({
      border: { bottom: { style: BorderStyle.SINGLE, size: 24, color: "FF0000", space: 1 } },
      children: [new TextRun({ text: "" })],
    }));
  }

  // 3. 发文字号（政务公文）
  if (structure.doc_number) {
    const docNum = substituteVars(structure.doc_number, data);
    children.push(makeParagraph(docNum, fonts.doc_number || fonts.body || {}, registry));
  }

  // 4. 标题
  if (structure.title) {
    const titleText = substituteVars(structure.title.text || "", data);
    children.push(makeHeading(titleText, structure.title.level || "H1", fonts.title || fonts.h1 || {}, registry));
  }

  // 5. 副标题
  if (structure.subtitle) {
    const subtitleText = substituteVars(structure.subtitle.text || "", data);
    children.push(makeParagraph(subtitleText, fonts.subtitle || fonts.h2 || {}, registry));
  }

  // 6. 正文章节
  if (structure.sections) {
    for (const section of structure.sections) {
      children.push(...buildSection(section, data, fonts, registry));
    }
  }

  // 7. 落款
  if (structure.signature) {
    const sigText = substituteVars(structure.signature.text_template || "${company_name}\n${publish_date}", data);
    children.push(makeParagraph(sigText, fonts.signature || fonts.body || {}, registry));
  }

  // 页面设置
  const page = preset.page || {};
  const margin = page.margin || { top: 1440, bottom: 1440, left: 1800, right: 1800 };

  // 构建文档
  const doc = new Document({
    creator: "announcement-skill",
    title: structure.title ? substituteVars(structure.title.text, data) : "公告",
    description: template.name_cn || "公告",
    styles: {
      default: {
        document: {
          run: { font: { ascii: "Times New Roman", eastAsia: "SimSun" }, size: 24 },
        },
      },
    },
    sections: [{
      properties: {
        page: {
          margin: {
            top: margin.top || 1440,
            bottom: margin.bottom || 1440,
            left: margin.left || 1800,
            right: margin.right || 1800,
            header: page.header_distance || 720,
            footer: page.footer_distance || 720,
          },
        },
      },
      children: children,
    }],
  });

  return doc;
}

// ============================================================================
// 主入口
// ============================================================================

async function main() {
  const opts = parseArgs();
  console.log(`[generate_docx] 模板: ${opts.template}`);
  console.log(`[generate_docx] 数据: ${opts.data}`);
  console.log(`[generate_docx] 输出: ${opts.output}`);

  // 加载资源
  const template = findTemplate(opts.template);
  console.log(`[generate_docx] 模板已加载: ${template.name_cn} (${template.institution_type}/${template.announcement_type})`);

  const data = loadJson(opts.data);
  const presetId = opts.preset || template.style_preset || "listed-disclosure";
  const preset = loadPreset(presetId);
  console.log(`[generate_docx] 风格预设: ${presetId}`);

  const registry = loadFontRegistry();
  if (registry) {
    console.log(`[generate_docx] 字体注册表已加载 (matplotlib默认: ${registry.matplotlib_default})`);
  }

  // 构建文档
  const doc = buildDocument(template, data, preset, registry);

  // 生成文件
  const buffer = await Packer.toBuffer(doc);
  fs.writeFileSync(opts.output, buffer);
  console.log(`[generate_docx] ✓ Word 文档已生成: ${opts.output} (${buffer.length} bytes)`);
}

main().catch(err => {
  console.error(`[generate_docx] ✗ 错误: ${err.message}`);
  console.error(err.stack);
  process.exit(1);
});
