"""
AI 仿写生成器：基于爆款笔记分析结果，生成新的小红书笔记内容。

支持的 LLM 后端（通过 llm_base_url 配置）：
  - OpenAI API (api.openai.com)
  - 国内兼容 OpenAI 格式的接口（DeepSeek / Qwen / Moonshot / 本地 Ollama 等）
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from .deconstructor import DeconstructResult

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"

# ── 数据结构 ──────────────────────────────────────────────────────────────────

@dataclass
class GeneratedNote:
    title: str
    content: str
    tags: list[str]
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "content": self.content,
            "tags": self.tags,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


# ── 核心生成器 ────────────────────────────────────────────────────────────────

class NoteGenerator:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout: int = 60,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # 429 自动重试配置：等待时长（秒）
    _RETRY_WAITS = [15, 30, 60]

    async def generate(
        self,
        topic: str,
        ref_notes: list[DeconstructResult] | None = None,
        extra_requirements: str = "",
        style_hint: str = "",
    ) -> GeneratedNote:
        """生成一篇新的小红书笔记，遇 429 自动重试最多 3 次。"""
        prompt = _build_prompt(topic, ref_notes, extra_requirements, style_hint)
        logger.info("生成笔记 topic=%s model=%s", topic, self.model)

        last_err: Exception | None = None
        for attempt, wait in enumerate([0] + self._RETRY_WAITS, start=1):
            if wait:
                logger.info("429 限流，第 %s 次重试，等待 %ss…", attempt - 1, wait)
                await asyncio.sleep(wait)
            try:
                raw = await self._call_llm(prompt)
                return _parse_response(raw, self.model)
            except _RateLimitError as exc:
                last_err = exc
                if attempt <= len(self._RETRY_WAITS):
                    logger.warning("触发限流，将在 %ss 后重试（第 %s/%s 次）",
                                   self._RETRY_WAITS[attempt - 1], attempt, len(self._RETRY_WAITS))
                    continue
                # 全部重试耗尽
                raise RuntimeError(
                    "连续触发 429 频率限制，自动重试 3 次仍失败。\n"
                    "建议：① 切换另一个免费模型  ② 等待 1-2 分钟后重试  "
                    "③ 使用 DeepSeek / Moonshot 等付费模型（更稳定）"
                ) from exc
            # 其他错误直接上抛
        raise last_err or RuntimeError("生成失败")

    async def _call_llm(self, prompt: str) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # OpenRouter 需要附加标识头（官方建议，用于路由限速豁免）
        if "openrouter" in self.base_url:
            headers["HTTP-Referer"] = "https://github.com/xhs-studio"
            headers["X-Title"] = "XHS-Studio"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": prompt},
            ],
            "temperature": 0.85,
            "max_tokens": 1500,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
            except httpx.ConnectError:
                raise RuntimeError(f"无法连接到 API 服务（{self.base_url}），请检查网络或 Base URL 配置")
            except httpx.TimeoutException:
                raise RuntimeError(f"API 请求超时（>{self.timeout}s），可尝试换用更快的模型")

            if resp.status_code == 401:
                raise RuntimeError(
                    "API Key 无效或已过期（401 Unauthorized）。\n"
                    "请检查：① Key 是否正确 ② Base URL 与服务商是否匹配 ③ Key 是否有余额"
                )
            if resp.status_code == 429:
                # 读取 Retry-After（若有）
                retry_after = resp.headers.get("retry-after") or resp.headers.get("x-ratelimit-reset-requests")
                raise _RateLimitError(retry_after)
            if resp.status_code == 400:
                detail = ""
                try:
                    detail = resp.json().get("error", {}).get("message", "")
                except Exception:
                    pass
                raise RuntimeError(f"请求参数错误（400）：{detail or resp.text[:200]}")
            if resp.status_code >= 500:
                raise RuntimeError(f"API 服务端错误（{resp.status_code}），请稍后重试")
            if resp.status_code >= 400:
                raise RuntimeError(f"API 请求失败（{resp.status_code}）：{resp.text[:200]}")

            return resp.json()


class _RateLimitError(Exception):
    """内部 429 标记异常，携带 Retry-After 信息。"""
    def __init__(self, retry_after: str | None = None) -> None:
        self.retry_after = retry_after
        super().__init__("rate_limit")


# ── Prompt 构造 ───────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """你是一位专业的小红书爆款内容创作专家，擅长撰写高互动率的图文笔记。

输出规则（必须严格遵守）：
1. 输出纯 JSON，不要有任何 markdown 代码块标记
2. JSON 字段：title（标题）、content（正文）、tags（标签数组，5-8个）
3. 标题：15-20字，包含数字/emoji/情感词至少1个，最多20字
4. 正文：300-600字，分段落，结尾有互动引导语
5. 标签：热门+精准，不加#号

示例输出格式：
{"title":"标题内容","content":"正文内容","tags":["标签1","标签2"]}"""


def _build_prompt(
    topic: str,
    ref_notes: list[DeconstructResult] | None,
    extra_req: str,
    style_hint: str,
) -> str:
    parts = [f"请为以下主题创作一篇小红书爆款笔记：\n主题：{topic}"]

    if style_hint:
        parts.append(f"风格要求：{style_hint}")

    if ref_notes:
        parts.append("\n参考的爆款笔记（请借鉴其结构和写作手法）：")
        for i, ref in enumerate(ref_notes[:3], 1):
            ta = ref.title_analysis
            ca = ref.content_analysis
            parts.append(
                f"\n【参考{i}】标题「{ref.title}」"
                f"（{ref.viral_score:.0f}分 | 点赞{ref.likes} 收藏{ref.collects}）\n"
                f"  写作公式：{ref.writing_formula}\n"
                f"  成功要素：{' '.join(ref.success_elements[:3])}\n"
                f"  开头Hook：{ca.hook}\n"
                f"  标签：{' '.join(f'#{t}' for t in ref.tags[:5])}"
            )

    if extra_req:
        parts.append(f"\n额外要求：{extra_req}")

    parts.append("\n请直接输出 JSON，不要有任何前缀或说明文字。")
    return "\n".join(parts)


# ── 响应解析 ─────────────────────────────────────────────────────────────────

def _parse_response(raw: dict, model: str) -> GeneratedNote:
    usage = raw.get("usage") or {}
    text = (
        (raw.get("choices") or [{}])[0]
        .get("message", {})
        .get("content", "")
        .strip()
    )

    # 尝试解析 JSON
    try:
        # 去掉可能存在的 markdown 代码块
        cleaned = text.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        obj = json.loads(cleaned)
        return GeneratedNote(
            title=obj.get("title", ""),
            content=obj.get("content", ""),
            tags=obj.get("tags", []),
            model=model,
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )
    except json.JSONDecodeError:
        logger.warning("LLM 返回非标准 JSON，尝试文本解析")
        return _fallback_parse(text, model, usage)


def _fallback_parse(text: str, model: str, usage: dict) -> GeneratedNote:
    import re
    # 尝试提取标题（第一行 / 【标题】...）
    title_match = re.search(r"(?:标题[：:]\s*)([^\n]{5,20})", text)
    title = title_match.group(1).strip() if title_match else text[:20]

    # 提取标签
    tags = re.findall(r"#(\w+)", text)[:8]

    # 正文（去掉标签行和标题行）
    content = re.sub(r"#\w+", "", text).strip()

    return GeneratedNote(
        title=title,
        content=content,
        tags=tags,
        model=model,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )
