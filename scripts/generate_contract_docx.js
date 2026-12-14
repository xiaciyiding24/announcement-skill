#!/usr/bin/env node
// -*- coding: utf-8 -*-
/**
 * 合同 Word 文档生成引擎
 *
 * 用 docx-js (npm `docx` 包) 生成合同 Word 文档。
 * 读取合同模板 JSON + 风格预设 JSON，按用户数据生成 .docx。
 *
 * 用法:
 *   node generate_contract_docx.js --template <template_id> --data <data.json> --output <output.docx> [--preset <preset_id>]
 *
 * 示例:
 *   node generate_contract_docx.js --template contract-procurement-standard --data data.json --output contract.docx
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
    console.error("用法: node generate_contract_docx.js --template <id> --data <data.json> --output <out.docx> [--preset <id>]");
    process.exit(1);
  }
  return opts;
}

function loadJson(p) {
  return JSON.parse(fs.readFileSync(p, "utf-8"));
}

function findTemplate(templateId) {
  // 递归扫描 templates 目录（合同模板带 contracts- 文件名前缀）
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir)) {
      const full = path.join(dir, entry);
      const stat = fs.statSync(full);
      if (stat.isDirectory()) {
        const r = walk(full);
        if (r) return r;
      } else if (entry.endsWith(".json") && !entry.startsWith("_")) {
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
  throw new Error(`合同模板未找到: ${templateId}`);
}

function substituteVars(text, data) {
  if (!text) return "";
  // 条件块 ${var:+content}
  text = text.replace(/\$\{(\w+):\+((?:[^{}]|\$\{\w+\})*)\}/g, (match, varName, content) => {
    const val = data[varName];
    if (val === undefined || val === null || val === "") return "";
    return content;
  });
  // 默认值块 ${var:-content}
  text = text.replace(/\$\{(\w+):-((?:[^{}]|\$\{\w+\})*)\}/g, (match, varName, content) => {
    const val = data[varName];
    if (val === undefined || val === null || val === "" ||
        (Array.isArray(val) && val.length === 0)) return content;
    return String(val);
  });
  // 普通变量替换
  return text.replace(/\$\{(\w+)\}/g, (match, key) => {
    const val = data[key];
    if (val === undefined || val === null) return `[${key}]`;
    return String(val);
  });
}

function loadPreset(presetId) {
  if (!presetId) return null;
  const presetPath = path.join(PRESETS_DIR, `${presetId}.json`);
  if (fs.existsSync(presetPath)) return loadJson(presetPath);
  return null;
}

function loadFontRegistry() {
  if (fs.existsSync(FONT_REGISTRY_PATH)) {
    try {
      return loadJson(FONT_REGISTRY_PATH);
    } catch (e) {
      return {};
    }
  }
  return {};
}

// ============================================================================
// 文档生成
// ============================================================================

function createHeading(text, level, fontConfig) {
  const headingLevels = {
    1: HeadingLevel.HEADING_1,
    2: HeadingLevel.HEADING_2,
    3: HeadingLevel.HEADING_3,
  };

  const config = fontConfig || {};
  const fontSize = config.size || (level === 1 ? 32 : level === 2 ? 28 : 24);

  return new Paragraph({
    children: [
      new TextRun({
        text: text,
        bold: true,
        size: fontSize,
        font: config.name || "宋体",
      }),
    ],
    heading: headingLevels[level] || HeadingLevel.HEADING_2,
    spacing: { before: 240, after: 120 },
    alignment: level === 1 ? AlignmentType.CENTER : AlignmentType.LEFT,
  });
}

function createParagraph(text, options = {}) {
  const { bold = false, indent = false, fontConfig = {} } = options;
  const config = fontConfig || {};

  return new Paragraph({
    children: [
      new TextRun({
        text: text,
        bold: bold,
        size: config.size || 24,
        font: config.name || "宋体",
      }),
    ],
    spacing: { before: 60, after: 60 },
    indent: indent ? { firstLine: convertMillimetersToTwip(7.4) } : undefined,
  });
}

function createSignatureBlock(template, data) {
  const clauses = template.clauses || {};
  const signatureText = substituteVars(clauses.signatures || "", data);

  const lines = signatureText.split("\n").filter(line => line.trim());
  const paragraphs = [];

  for (const line of lines) {
    paragraphs.push(createParagraph(line, { fontConfig: { size: 24 } }));
  }

  return paragraphs;
}

async function generateContractDocx(template, data, outputPath, presetId) {
  const preset = loadPreset(presetId);
  const fontRegistry = loadFontRegistry();
  const clauses = template.clauses || {};

  // 合同专用页面设置：A4 纵向，页边距 3cm
  const pageConfig = {
    size: {
      width: convertMillimetersToTwip(210),
      height: convertMillimetersToTwip(297),
    },
    margin: {
      top: convertMillimetersToTwip(30),
      bottom: convertMillimetersToTwip(30),
      left: convertMillimetersToTwip(30),
      right: convertMillimetersToTwip(30),
    },
  };

  // 合同标题
  const title = template.name_cn || "合同";
  const titleParagraph = createHeading(title, 1, { size: 36, name: "黑体" });

  // 合同编号
  const contractNumber = data.contract_number ? createParagraph(`合同编号：${data.contract_number}`, { fontConfig: { size: 24 } }) : null;

  // 各条款段落
  const sections = [];

  // 前言
  if (clauses.preamble) {
    sections.push(createParagraph(substituteVars(clauses.preamble, data), { indent: true }));
  }

  // 定义条款
  if (clauses.definitions) {
    sections.push(createHeading("第一条 定义与解释", 2));
    sections.push(createParagraph(substituteVars(clauses.definitions, data), { indent: true }));
  }

  // 标的条款
  if (clauses.subject_matter) {
    sections.push(createHeading("第二条 合同标的", 2));
    sections.push(createParagraph(substituteVars(clauses.subject_matter, data), { indent: true }));
  }

  // 价款与支付
  if (clauses.price_payment) {
    sections.push(createHeading("第三条 价款与支付", 2));
    sections.push(createParagraph(substituteVars(clauses.price_payment, data), { indent: true }));
  }

  // 交付条款
  if (clauses.delivery) {
    sections.push(createHeading("第四条 交付与履行", 2));
    sections.push(createParagraph(substituteVars(clauses.delivery, data), { indent: true }));
  }

  // 验收条款
  if (clauses.acceptance) {
    sections.push(createHeading("第五条 验收与确认", 2));
    sections.push(createParagraph(substituteVars(clauses.acceptance, data), { indent: true }));
  }

  // 质保条款
  if (clauses.warranty) {
    sections.push(createHeading("第六条 质量保证", 2));
    sections.push(createParagraph(substituteVars(clauses.warranty, data), { indent: true }));
  }

  // 违约责任
  if (clauses.liability) {
    sections.push(createHeading("第七条 违约责任", 2));
    sections.push(createParagraph(substituteVars(clauses.liability, data), { indent: true }));
  }

  // 保密条款
  if (clauses.confidentiality) {
    sections.push(createHeading("第八条 保密义务", 2));
    sections.push(createParagraph(substituteVars(clauses.confidentiality, data), { indent: true }));
  }

  // 知识产权
  if (clauses.intellectual_property) {
    sections.push(createHeading("第九条 知识产权", 2));
    sections.push(createParagraph(substituteVars(clauses.intellectual_property, data), { indent: true }));
  }

  // 合同终止
  if (clauses.termination) {
    sections.push(createHeading("第十条 合同终止", 2));
    sections.push(createParagraph(substituteVars(clauses.termination, data), { indent: true }));
  }

  // 争议解决
  if (clauses.dispute) {
    sections.push(createHeading("第十一条 争议解决", 2));
    sections.push(createParagraph(substituteVars(clauses.dispute, data), { indent: true }));
  }

  // 不可抗力
  if (clauses.force_majeure) {
    sections.push(createHeading("第十二条 不可抗力", 2));
    sections.push(createParagraph(substituteVars(clauses.force_majeure, data), { indent: true }));
  }

  // 其他约定
  if (clauses.miscellaneous) {
    sections.push(createHeading("第十三条 其他约定", 2));
    sections.push(createParagraph(substituteVars(clauses.miscellaneous, data), { indent: true }));
  }

  // 附件清单
  sections.push(createHeading("附件清单", 2));
  sections.push(createParagraph("1. 附件一：________"));
  sections.push(createParagraph("2. 附件二：________"));

  // 签署栏
  sections.push(createHeading("签署栏", 2));
  sections.push(...createSignatureBlock(template, data));

  // 创建文档
  const doc = new Document({
    styles: {
      default: {
        document: {
          run: {
            size: 24,
            font: "宋体",
          },
        },
      },
    },
    sections: [
      {
        properties: {
          page: pageConfig,
        },
        children: [
          titleParagraph,
          ...(contractNumber ? [contractNumber] : []),
          ...sections,
        ],
      },
    ],
  });

  // 生成文件
  const buffer = await Packer.toBuffer(doc);
  const outputPathResolved = path.resolve(outputPath);
  fs.writeFileSync(outputPathResolved, buffer);
  console.log(`合同 Word 文档已生成：${outputPathResolved}`);
  console.log(`文件大小：${(buffer.length / 1024).toFixed(2)} KB`);
}

// ============================================================================
// 主函数
// ============================================================================

async function main() {
  const opts = parseArgs();

  try {
    const template = findTemplate(opts.template);
    const data = loadJson(opts.data);
    await generateContractDocx(template, data, opts.output, opts.preset);
  } catch (err) {
    console.error(`错误：${err.message}`);
    process.exit(1);
  }
}

main();
