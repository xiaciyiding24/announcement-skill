#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片 OCR 脚本：默认使用免 Key 的 PaddleOCR，可显式启用 GPT-4o vision 增强。

使用系统 Python 3.11 运行（路径见 setup.sh 检测结果或环境变量 ANNOUNCEMENT_SYS_PY311；核心依赖 paddleocr / PIL；openai 仅 --gpt-fallback 需要）：
  python scripts/ocr_image.py \\
      --input <img.png> --output <result.json> [--lang ch] [--gpt-fallback]

输出 schema:
  { 文件名, 识别方式(paddleocr/gpt4o), 正文markdown, 置信度, bbox_count }
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from pathlib import Path

if sys.platform == "win32":  # 宿主接管输出流时静默跳过，避免 import 期抛错
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass

from _paths import SKILL_DIR

# 图片最小尺寸（像素）
MIN_IMAGE_SIZE = 100
# OCR 置信度门槛
OCR_CONF_THRESHOLD = 0.6
# 支持的图片格式
SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

# 元信息正则（用于从识别文本中提取统一 schema 字段）
STOCK_CODE_RE = re.compile(r"证券代码[:：\s]*([0-9]{6})")
DATE_RE = re.compile(r"(19|20)\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}日?")

# MIME 映射
EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


# --------------------------------------------------------------------------- #
# 图片校验
# --------------------------------------------------------------------------- #
def validate_image(img_path: Path):
    """用 PIL 打开并校验图片，返回 PIL Image 对象。失败抛异常。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("缺少 PIL 依赖（pip install Pillow）") from exc

    if not img_path.exists():
        raise FileNotFoundError(f"图片不存在: {img_path}")
    if img_path.suffix.lower() not in SUPPORTED_EXTS:
        raise ValueError(f"不支持的图片格式: {img_path.suffix}（支持 {sorted(SUPPORTED_EXTS)}）")

    try:
        img = Image.open(str(img_path))
        img.load()  # 确保数据可读
    except Exception as exc:
        raise RuntimeError(f"PIL 打开图片失败: {exc}") from exc

    width, height = img.size
    if width < MIN_IMAGE_SIZE or height < MIN_IMAGE_SIZE:
        raise ValueError(
            f"图片尺寸过小: {width}x{height}，要求宽高均 >= {MIN_IMAGE_SIZE}px"
        )
    return img


# --------------------------------------------------------------------------- #
# PaddleOCR
# --------------------------------------------------------------------------- #
def init_paddle(lang: str):
    """初始化 PaddleOCR，失败返回 None。"""
    try:
        from paddleocr import PaddleOCR
    except Exception as exc:
        print(f"[WARN] PaddleOCR 导入失败: {exc}", file=sys.stderr)
        return None
    try:
        return PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)
    except TypeError:
        try:
            return PaddleOCR(use_angle_cls=True, lang=lang)
        except Exception as exc:
            print(f"[WARN] PaddleOCR 初始化失败: {exc}", file=sys.stderr)
            return None
    except Exception as exc:
        print(f"[WARN] PaddleOCR 初始化失败: {exc}", file=sys.stderr)
        return None


def _sort_ocr_lines(ocr_lines):
    """按 bbox y0/x0 排序（行分桶）。"""
    parsed = []
    for line in ocr_lines or []:
        try:
            bbox, (text, conf) = line
            y0 = bbox[0][1]
            x0 = bbox[0][0]
            parsed.append((y0, x0, text, conf))
        except (ValueError, TypeError):
            continue
    parsed.sort(key=lambda t: t[1])
    parsed.sort(key=lambda t: round(t[0] / 15))
    return parsed


def paddle_ocr_image(ocr_engine, img_path, conf_threshold=OCR_CONF_THRESHOLD):
    """对单张图片做 PaddleOCR，返回 (markdown, items, avg_conf)。"""
    if ocr_engine is None:
        return "", [], 0.0
    try:
        result = ocr_engine.ocr(str(img_path), cls=True)
    except Exception as exc:
        print(f"[WARN] OCR 失败 {img_path}: {exc}", file=sys.stderr)
        return "", [], 0.0
    if not result or result[0] is None:
        return "", [], 0.0
    items = _sort_ocr_lines(result[0])
    kept = [it for it in items if it[3] >= conf_threshold]
    if not kept:
        kept = items
    # 同行用空格连接，跨行换行
    lines = []
    current_bucket = None
    current_parts = []
    for y0, x0, text, conf in kept:
        bucket = round(y0 / 15)
        if current_bucket is None or bucket != current_bucket:
            if current_parts:
                lines.append(" ".join(current_parts))
            current_bucket = bucket
            current_parts = [text]
        else:
            current_parts.append(text)
    if current_parts:
        lines.append(" ".join(current_parts))
    markdown = "\n".join(lines)
    confs = [it[3] for it in kept]
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return markdown, kept, avg_conf


# --------------------------------------------------------------------------- #
# GPT-4o vision 兜底
# --------------------------------------------------------------------------- #
GPT4O_PROMPT = (
    "请识别图片中的所有文字内容，按阅读顺序输出结构化 Markdown。\n"
    "要求：\n"
    "1. 保留标题层级（# / ## / ###）\n"
    "2. 表格用 Markdown table 语法\n"
    "3. 列表用 - 或 1. 语法\n"
    "4. 印章、手写、水印等无法识别的内容用 [印章]/[手写] 等占位\n"
    "5. 仅输出识别到的文字内容，不要添加解释说明\n"
)


def gpt4o_ocr(img_path: Path):
    """用 GPT-4o vision 识别图片，返回 (markdown, confidence)。"""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY 环境变量未设置，无法启用 GPT-4o 兜底")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("缺少 openai 依赖（pip install openai）") from exc

    mime = EXT_TO_MIME.get(img_path.suffix.lower(), "image/png")
    with open(img_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")

    client = OpenAI(api_key=api_key)
    # 兼容 base_url 自定义（如代理）
    base_url = os.environ.get("OPENAI_BASE_URL")
    if base_url:
        client = OpenAI(api_key=api_key, base_url=base_url)

    model = os.environ.get("OCR_GPT_MODEL", "gpt-4o")
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": GPT4O_PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
            max_tokens=4096,
            temperature=0,
        )
    except Exception as exc:
        raise RuntimeError(f"GPT-4o 调用失败: {exc}") from exc

    markdown = ""
    if response.choices:
        markdown = response.choices[0].message.content or ""
    return markdown, 0.9  # GPT 不返回逐字置信度，给固定经验值


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def ocr_image(input_path: str, lang: str, gpt_fallback: bool) -> dict:
    img_path = Path(input_path)
    pil_img = validate_image(img_path)

    # 优先 PaddleOCR
    ocr_engine = init_paddle(lang)
    method = "paddleocr"
    markdown = ""
    confidence = 0.0
    bbox_count = 0

    if ocr_engine is not None:
        markdown, items, confidence = paddle_ocr_image(ocr_engine, img_path)
        bbox_count = len(items)
        print(f"[INFO] PaddleOCR 完成: {bbox_count} 个文本块, 置信度={confidence:.3f}",
              file=sys.stderr)
    else:
        print("[WARN] PaddleOCR 不可用", file=sys.stderr)

    # GPT vision 仅在用户显式指定 --gpt-fallback 时启用；默认流程完全免 Key
    need_gpt = gpt_fallback

    if need_gpt:
        if not os.environ.get("OPENAI_API_KEY"):
            print("[WARN] --gpt-fallback 已启用但未设置 OPENAI_API_KEY，跳过 GPT 兜底",
                  file=sys.stderr)
        else:
            print("[INFO] 启用 GPT-4o vision 兜底...", file=sys.stderr)
            try:
                gpt_md, gpt_conf = gpt4o_ocr(img_path)
                if gpt_md.strip():
                    markdown = gpt_md
                    confidence = gpt_conf
                    bbox_count = 0  # GPT 不返回 bbox
                    method = "gpt4o"
                    print("[INFO] GPT-4o 兜底成功", file=sys.stderr)
            except RuntimeError as exc:
                print(f"[WARN] GPT-4o 兜底失败: {exc}", file=sys.stderr)

    # 统一 schema 顶层字段（SKILL.md 声明），原有键全部保留
    title = ""
    for line in markdown.split("\n"):
        line = line.strip().lstrip("#").strip()
        if line and not line.startswith("<!--"):
            title = line
            break
    if not title:
        title = img_path.stem
    m = STOCK_CODE_RE.search(markdown)
    stock_code = m.group(1) if m else ""
    publish_date = DATE_RE.search(markdown)
    publish_date = publish_date.group(0) if publish_date else ""

    result = {
        # SKILL.md 统一 schema 顶层字段
        "标题": title,
        "证券代码": stock_code,
        "发布日期": publish_date,
        "来源": str(img_path.resolve()),
        "原文markdown": markdown,
        "关联URL": "",
        "解析方式": method,
        "表格": [],
        # 原有字段（向后兼容）
        "文件名": img_path.name,
        "文件路径": str(img_path.resolve()),
        "识别方式": method,
        "正文markdown": markdown,
        "置信度": round(float(confidence), 4),
        "bbox_count": bbox_count,
        "ocr语言": lang,
        "图片尺寸": list(pil_img.size),
    }
    return result


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="图片 OCR：PaddleOCR 主引擎 + GPT-4o vision 兜底",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", default="", help="输入图片路径")
    parser.add_argument("--output", default="", help="输出 JSON 路径")
    parser.add_argument("--lang", default="ch", help="PaddleOCR 语言（ch/en/...），默认 ch")
    parser.add_argument("--gpt-fallback", action="store_true",
                        help="复杂排版/印章/手写时启用 GPT-4o vision 兜底")
    return parser


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.input:
        parser.error("缺少 --input 参数")
    if not args.output:
        parser.error("缺少 --output 参数")

    try:
        result = ocr_image(args.input, args.lang, args.gpt_fallback)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"[ERROR] OCR 失败: {exc}", file=sys.stderr)
        return 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"[OK] 识别完成: 方式={result['识别方式']}, "
          f"bbox={result['bbox_count']}, 置信度={result['置信度']}", file=sys.stderr)
    print(f"[OK] 结果已写入: {output_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
