#!/usr/bin/env bash
# announcement-skill 环境检测与依赖安装入口
# 用法: bash "<skill_dir>/setup.sh" [--install]
# --install: 尝试安装缺失依赖（pip/npm）

set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$SCRIPT_DIR"
DEFAULT_PY="${PYTHON:-python}"
# 系统 Python 3.11 探测：环境变量优先，否则 LOCALAPPDATA 常见路径，否则回退默认 python
if [[ -n "${ANNOUNCEMENT_SYS_PY311:-}" ]]; then
    SYS_PY="$ANNOUNCEMENT_SYS_PY311"
elif [[ -n "${LOCALAPPDATA:-}" && -f "${LOCALAPPDATA}/Programs/Python/Python311/python.exe" ]]; then
    SYS_PY="${LOCALAPPDATA}/Programs/Python/Python311/python.exe"
else
    SYS_PY="$DEFAULT_PY"
fi
INSTALL="${1:-}"

echo "============================================"
echo "  announcement-skill 环境检测"
echo "============================================"
echo "[skill_dir] $SKILL_DIR"
echo "[default python] $DEFAULT_PY"
echo "[system python3.11] $SYS_PY"
echo ""

# 1. 跑 env_check.py 输出 JSON 报告
echo "=== 环境检测报告 (JSON) ==="
"$DEFAULT_PY" "$SKILL_DIR/scripts/env_check.py"

# 2. 如指定 --install，尝试装缺失依赖
if [[ "$INSTALL" == "--install" ]]; then
    echo ""
    echo "=== 开始安装缺失依赖 ==="

    # 默认 python 依赖
    echo "[1/4] 默认 python 核心依赖 (requests/bs4/lxml/openpyxl/python-docx/Pillow)..."
    "$DEFAULT_PY" -m pip install --quiet --disable-pip-version-check \
        requests beautifulsoup4 lxml httpx openpyxl python-docx Pillow 2>&1 | tail -5

    # 系统 Python 3.11 OCR/PDF 全栈
    if [[ -f "$SYS_PY" ]]; then
        echo "[2/4] 系统 Python 3.11 依赖 (PyMuPDF/pdfplumber/paddleocr/pytesseract/playwright)..."
        "$SYS_PY" -m pip install --quiet --disable-pip-version-check \
            PyMuPDF pdfplumber paddleocr pytesseract playwright Pillow 2>&1 | tail -5
        echo "[2b/4] Playwright 浏览器二进制..."
        "$SYS_PY" -m playwright install chromium 2>&1 | tail -3
    else
        echo "[2/4] 系统 Python 3.11 未找到 ($SYS_PY)，跳过 OCR/PDF 依赖安装"
    fi

    # Node docx 包
    echo "[3/4] Node docx 包..."
    NODE_BIN="$(command -v node || command -v node.exe)"
    if [[ -n "$NODE_BIN" ]]; then
        NODE_DIR="$(dirname "$NODE_BIN")"
        # 在 skill 目录下装本地 docx，避免全局污染
        cd "$SKILL_DIR" && npm install --silent docx image-size 2>&1 | tail -3
    else
        echo "  Node 未找到，跳过"
    fi

    # LibreOffice 提示（无法自动装）
    echo "[4/4] LibreOffice 检测..."
    if command -v libreoffice >/dev/null 2>&1 || command -v soffice >/dev/null 2>&1; then
        echo "  LibreOffice 已安装"
    else
        echo "  [警告] LibreOffice 未检测到，Word->PDF 转换不可用"
        echo "  请手动安装: https://www.libreoffice.org/download/"
    fi

    # 重新检测
    echo ""
    echo "=== 安装后重新检测 ==="
    "$DEFAULT_PY" "$SKILL_DIR/scripts/env_check.py"
fi

echo ""
echo "============================================"
echo "  检测完成。分支就绪状态见 branches_ready 字段"
echo "============================================"
