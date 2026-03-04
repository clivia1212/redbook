"""
图片解构分析：调用视觉模型分析上传图片的构图、风格、色彩、元素，
并输出适合生图的提示词建议。
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import httpx

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
VISION_MODELS = [
    "google/gemini-2.5-flash-preview",
    "google/gemini-2.5-flash",
    "openai/gpt-4o",
    "openai/gpt-4o-mini",
    "anthropic/claude-3-5-sonnet",
]

ANALYSIS_PROMPT = """请对这张图片进行解构分析，按以下结构用 JSON 格式回复（不要 markdown 代码块，纯 JSON）：

{
  "composition": "构图描述（如：中心构图、三分法、对称等）",
  "style": "风格描述（如：ins风、日系、赛博朋克等）",
  "colors": "主色调与配色分析",
  "elements": "画面主要元素列表",
  "mood": "画面氛围/情绪",
  "suggested_prompts": ["适合 AI 生图的提示词1", "提示词2", "提示词3"]
}

要求：suggested_prompts 应是完整、可直接用于文生图的英文或中文提示词，风格明确、场景具体。"""


def _get_api_key() -> str:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        cfg = Path(__file__).resolve().parent.parent / "config.json"
        if cfg.exists():
            data = json.loads(cfg.read_text(encoding="utf-8"))
            return (data.get("openrouter_api_key") or data.get("gemini_api_key") or "").strip()
    except Exception:
        pass
    return ""


def analyze_image(
    image_path: str,
    api_key: str | None = None,
    model: str | None = None,
) -> dict:
    """
    分析图片，返回解构结果与生图提示词建议。
    """
    path = Path(image_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"图片不存在: {image_path}")

    key = (api_key or "").strip() or _get_api_key()
    if not key:
        raise ValueError("请提供 OpenRouter API Key（config.json 或环境变量 OPENROUTER_API_KEY）")

    # 读取并 base64 编码
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode()

    ext = path.suffix.lower()
    mime = "image/png" if ext in {".png"} else "image/jpeg"
    if ext in {".webp"}:
        mime = "image/webp"
    if ext in {".gif"}:
        mime = "image/gif"

    content = [
        {"type": "text", "text": ANALYSIS_PROMPT},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
    ]

    model_id = (model or "").strip() or VISION_MODELS[0]
    models_to_try = [model_id] if model_id in VISION_MODELS else [model_id]
    models_to_try.extend([m for m in VISION_MODELS if m not in models_to_try])

    last_err = None
    for mid in models_to_try:
        try:
            with httpx.Client(timeout=60) as client:
                r = client.post(
                    OPENROUTER_URL,
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                        "HTTP-Referer": "https://github.com/xhs-studio",
                    },
                    json={
                        "model": mid,
                        "messages": [{"role": "user", "content": content}],
                    },
                )
            if r.status_code != 200:
                last_err = r.text
                continue

            data = r.json()
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
            # 解析 JSON
            text = text.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            text = text.strip()
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                parsed = {"raw": text, "suggested_prompts": []}
            return parsed
        except json.JSONDecodeError:
            return {"raw": text, "suggested_prompts": [], "parse_error": True}
        except Exception as e:
            last_err = str(e)
            continue

    raise RuntimeError(f"分析失败: {last_err or '未知错误'}")
