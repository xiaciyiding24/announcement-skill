#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地大模型客户端（离线可用，零云端依赖）。

自动探测常见本地 LLM 服务端点，提供 OpenAI 兼容的对话/补全接口。
支持：Ollama、LM Studio、llama.cpp server、vLLM、通用 OpenAI 兼容端点。

探测顺序（按常见程度）：
  1. Ollama:      http://localhost:11434/v1
  2. LM Studio:   http://localhost:1234/v1
  3. llama.cpp:   http://localhost:8080/v1
  4. vLLM:        http://localhost:8000/v1
  5. 自定义:      $ANNOUNCEMENT_LLM_ENDPOINT

所有调用均为离线本地请求，不依赖任何云端 API。

用法：
    from local_llm import LocalLLM

    llm = LocalLLM()  # 自动探测
    if llm.available:
        reply = llm.chat("请审核这段公告...")
        print(reply)

    # 指定模型
    llm = LocalLLM(model="qwen2.5:7b")

    # 指定端点
    llm = LocalLLM(endpoint="http://localhost:11434/v1", model="qwen2.5:7b")

CLI：
    python local_llm.py status          # 显示连接状态
    python local_llm.py models           # 列出可用模型
    python local_llm.py chat "你好"      # 快速测试
    python local_llm.py test             # 运行完整诊断
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------
# 已知的本地 LLM 端点
# ---------------------------------------------------------------------------

KNOWN_ENDPOINTS = [
    ("Ollama", "http://localhost:11434/v1"),
    ("LM Studio", "http://localhost:1234/v1"),
    ("llama.cpp", "http://localhost:8080/v1"),
    ("vLLM", "http://localhost:8000/v1"),
]


class LocalLLM:
    """本地大模型客户端。

    自动探测可用的本地端点，提供 chat/completions 接口。

    Attributes:
        available: 是否成功连接到本地 LLM
        endpoint:  实际使用的 API 端点 URL
        model:     使用的模型名称
        provider:  识别出的服务提供者名称
        models:    可用模型列表（如果探测成功）
    """

    def __init__(
        self,
        endpoint: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
    ):
        self._endpoint = endpoint
        self._model = model
        self._timeout = timeout
        self.available = False
        self.endpoint = ""
        self.model = ""
        self.provider = "unknown"
        self.models: list[str] = []

        self._detect()

    # ------------------------------------------------------------------
    # 自动探测
    # ------------------------------------------------------------------

    def _detect(self) -> None:
        """探测可用的本地 LLM 端点。"""
        # 1. 环境变量优先
        env_ep = os.environ.get("ANNOUNCEMENT_LLM_ENDPOINT", "")
        if env_ep:
            self._try_endpoint("custom", env_ep.rstrip("/"), self._model)
            if self.available:
                return

        # 2. 用户指定端点
        if self._endpoint:
            self._try_endpoint("custom", self._endpoint.rstrip("/"), self._model)
            if self.available:
                return

        # 3. 遍历已知端点
        for name, url in KNOWN_ENDPOINTS:
            self._try_endpoint(name, url, self._model)
            if self.available:
                return

    def _try_endpoint(self, name: str, url: str, model: str | None) -> None:
        """尝试连接某个端点。"""
        try:
            # 先试 /models
            models_url = url.rstrip("/") + "/models"
            req = urllib.request.Request(models_url, headers={"Accept": "application/json"})
            resp = urllib.request.urlopen(req, timeout=3.0)
            data = json.loads(resp.read().decode("utf-8"))

            # 提取模型列表
            model_list: list[str] = []
            if isinstance(data, dict):
                items = data.get("data", data.get("models", []))
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            m = item.get("id", item.get("name", ""))
                            if m:
                                model_list.append(str(m))
                        elif isinstance(item, str):
                            model_list.append(item)

            if not model_list:
                # 有些端点 /models 不可用，直接尝试 chat
                model_list = []

            # 选择模型
            if model:
                chosen = model
            elif model_list:
                chosen = model_list[0]
            else:
                chosen = ""

            # 验证 chat 接口
            if chosen:
                test_ok = self._test_chat(url, chosen)
                if test_ok:
                    self.available = True
                    self.endpoint = url
                    self.model = chosen
                    self.provider = name
                    self.models = model_list
                    return
        except (urllib.error.URLError, urllib.error.HTTPError,
                OSError, json.JSONDecodeError, TimeoutError):
            pass

    def _test_chat(self, url: str, model: str) -> bool:
        """测试 chat completions 接口。"""
        try:
            chat_url = url.rstrip("/") + "/chat/completions"
            payload = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "Hi"}],
                "max_tokens": 5,
                "temperature": 0,
            }).encode("utf-8")
            req = urllib.request.Request(
                chat_url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                method="POST",
            )
            resp = urllib.request.urlopen(req, timeout=3.0)
            data = json.loads(resp.read().decode("utf-8"))
            return "choices" in data and len(data["choices"]) > 0
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 公开方法
    # ------------------------------------------------------------------

    def chat(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 2048,
        temperature: float = 0.1,
        stream: bool = False,
    ) -> str:
        """发送对话请求，返回模型回复文本。

        Args:
            prompt: 用户消息
            system: 系统提示（可选）
            max_tokens: 最大输出长度
            temperature: 随机性（0=确定性，1=创造性）
            stream: 是否流式输出（暂不支持，保留参数）

        Returns:
            模型回复文本，失败返回空字符串
        """
        if not self.available:
            return ""

        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        return self._call_api(messages, max_tokens, temperature)

    def review_semantic(self, brief_md: str) -> str:
        """对语义复核简报进行深度审核。

        Args:
            brief_md: 由 audit_announcement.py 生成的语义复核简报（Markdown）

        Returns:
            复核结论（Markdown），失败返回空字符串
        """
        system_prompt = (
            "你是一位资深公告审核专家。请严格按照 references/custom-audit-rules.md 的六维清单，"
            "对以下公告做语义复核。逐项给出结论：通过 / 需修改（附具体建议）。"
            "只输出复核结论，不要重复简报内容。"
        )
        return self.chat(brief_md, system=system_prompt, temperature=0.1)

    def suggest_template(self, announcement_text: str) -> str:
        """从公告文本中提取模板结构建议。

        Args:
            announcement_text: 公告全文

        Returns:
            模板候选（JSON），失败返回空字符串
        """
        system_prompt = (
            "你是一位公告模板设计师。请分析以下公告文本，提取其结构："
            "1) 识别公告类型和机构类型；"
            "2) 列出章节标题；"
            "3) 提取所有需要填写的字段（如公司名称、日期、金额等）；"
            "4) 输出 JSON 格式的模板候选。"
            "只输出 JSON，不要其他内容。"
        )
        return self.chat(announcement_text, system=system_prompt, temperature=0)

    def _call_api(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> str:
        """底层 API 调用。"""
        try:
            chat_url = self.endpoint.rstrip("/") + "/chat/completions"
            payload = json.dumps({
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }).encode("utf-8")
            req = urllib.request.Request(
                chat_url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                method="POST",
            )
            resp = urllib.request.urlopen(req, timeout=self._timeout * 2)
            data = json.loads(resp.read().decode("utf-8"))
            if "choices" in data and data["choices"]:
                content = data["choices"][0].get("message", {}).get("content", "")
                return str(content)
            return ""
        except Exception as e:
            print(f"[local_llm] API 调用失败: {e}", file=sys.stderr)
            return ""

    # ------------------------------------------------------------------
    # 状态与诊断
    # ------------------------------------------------------------------

    def status_report(self) -> str:
        """生成连接状态报告。"""
        if self.available:
            lines = [
                f"✅ 本地大模型已连接",
                f"   端点:   {self.endpoint}",
                f"   模型:   {self.model}",
                f"   来源:   {self.provider}",
                f"   可用模型数: {len(self.models)}",
            ]
            if self.models:
                lines.append(f"   模型列表: {', '.join(self.models[:8])}"
                             f"{'...' if len(self.models) > 8 else ''}")
        else:
            lines = [
                "❌ 未检测到可用的本地大模型",
                "",
                "已尝试以下端点：",
            ]
            for name, url in KNOWN_ENDPOINTS:
                lines.append(f"   - {name}: {url}")
            lines += [
                "",
                "如何启用：",
                "  1. 安装 Ollama: https://ollama.com",
                "  2. 下载模型: ollama pull qwen2.5:7b",
                "  3. 或设置 $env:ANNOUNCEMENT_LLM_ENDPOINT 指向你的端点",
                "",
                "当前状态：离线审核功能（确定性规则引擎）不受影响，仍可正常使用。",
                "本地大模型仅用于增强语义复核和模板建议，非必需。",
            ]
        return "\n".join(lines)


# ============================================================================
# CLI
# ============================================================================

def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    if not argv:
        llm = LocalLLM()
        print(llm.status_report())
        return 0 if llm.available else 1

    cmd = argv[0].lower()

    if cmd == "status":
        llm = LocalLLM()
        print(llm.status_report())
        return 0 if llm.available else 1

    elif cmd == "models":
        llm = LocalLLM()
        if llm.available:
            print(f"端点: {llm.endpoint}")
            print(f"提供者: {llm.provider}")
            print(f"当前模型: {llm.model}")
            print(f"可用模型 ({len(llm.models)}):")
            for m in llm.models:
                print(f"  - {m}")
            return 0
        else:
            print(llm.status_report())
            return 1

    elif cmd == "chat":
        if len(argv) < 2:
            print("用法: python local_llm.py chat <消息>", file=sys.stderr)
            return 2
        llm = LocalLLM()
        if not llm.available:
            print(llm.status_report())
            return 1
        reply = llm.chat(" ".join(argv[1:]))
        print(reply)
        return 0

    elif cmd == "test":
        print("=" * 50)
        print("本地大模型诊断")
        print("=" * 50)
        for name, url in KNOWN_ENDPOINTS:
            try:
                req = urllib.request.Request(
                    url.rstrip("/") + "/models",
                    headers={"Accept": "application/json"},
                )
                urllib.request.urlopen(req, timeout=3)
                print(f"  ✅ {name}: {url} - 可连接")
            except Exception as e:
                print(f"  ❌ {name}: {url} - 无法连接 ({e})")

        print()
        llm = LocalLLM()
        if llm.available:
            print(f"✅ 选用: {llm.provider} @ {llm.endpoint}")
            print(f"   模型: {llm.model}")
            print()
            print("测试对话...")
            start = time.time()
            reply = llm.chat("请用一句话介绍你自己")
            elapsed = time.time() - start
            if reply:
                print(f"   回复 ({elapsed:.1f}s): {reply[:200]}")
            else:
                print("   回复: (空)")
        else:
            print("❌ 未找到可用的本地大模型")
        return 0 if llm.available else 1

    else:
        print(f"未知命令: {cmd}", file=sys.stderr)
        print("可用: status, models, chat, test", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
