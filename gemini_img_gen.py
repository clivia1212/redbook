#!/usr/bin/env python3
"""
AI 生图模块：通过 OpenRouter 调用图片生成模型。
"""

import base64
import json
import os
import sys
from io import BytesIO
from pathlib import Path

try:
    import httpx
    from PIL import Image
except ImportError as e:
    print("请先安装依赖: pip install httpx pillow python-dotenv", file=sys.stderr)
    raise SystemExit(1) from e

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = lambda: None

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# 按优先级尝试的模型（404 时自动切换）
# Flux 需 modalities=["image"]，Gemini 需 ["image","text"]
MODEL_FALLBACKS = [
    ("black-forest-labs/flux.2-pro", ["image"]),
    ("black-forest-labs/flux.2-flex", ["image"]),
    ("google/gemini-2.5-flash-image-preview", ["image", "text"]),
    ("google/gemini-2.5-flash-image", ["image", "text"]),
]
DEFAULT_MODEL = MODEL_FALLBACKS[0][0]


def _get_api_key() -> str:
    """从环境变量或 config.json 获取 OpenRouter API Key。"""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        cfg_path = Path(__file__).parent / "config.json"
        if cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            key = (data.get("openrouter_api_key") or data.get("gemini_api_key") or "").strip()
            if key:
                return key
    except Exception:
        pass
    return ""


def generate_image(
    prompt: str,
    image_path: str | None = None,
    output_path: str = "output.png",
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
) -> str | None:
    """
    根据提示词和可选图片生成/编辑图片（通过 OpenRouter）。
    """
    key = (api_key or "").strip() or _get_api_key()
    if not key:
        raise ValueError(
            "请设置 OPENROUTER_API_KEY 或 config.json 中的 openrouter_api_key。"
            "获取地址：https://openrouter.ai/keys"
        )

    load_dotenv()

    # 构建消息内容
    content = [{"type": "text", "text": prompt}]
    if image_path and Path(image_path).exists():
        img = Image.open(image_path)
        buf = BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{b64}"},
        })

    model_mods = {mid: mods for mid, mods in MODEL_FALLBACKS}
    models_to_try = [(model, model_mods.get(model, ["image", "text"]))]
    for mid, mods in MODEL_FALLBACKS:
        if mid != model:
            models_to_try.append((mid, mods))

    resp = None
    for i, (model_id, modalities) in enumerate(models_to_try):
        payload = {
            "model": model_id,
            "messages": [{"role": "user", "content": content}],
            "modalities": modalities,
        }
        with httpx.Client(timeout=120) as client:
            r = client.post(
                OPENROUTER_URL,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://github.com/xhs-studio",
                },
                json=payload,
            )
        resp = r
        if r.status_code == 200:
            break
        if r.status_code == 404 and i < len(models_to_try) - 1:
            continue
        break

    if resp.status_code != 200:
        err = resp.text
        try:
            data = resp.json()
            err = data.get("error", {}).get("message", err)
        except Exception:
            pass
        raise RuntimeError(f"OpenRouter API 错误 ({resp.status_code}): {err}")

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        return None
    message = choices[0].get("message") or {}
    images = message.get("images") or []
    if not images:
        return None

    # 提取 base64 图片
    img_data = images[0]
    url = img_data.get("image_url", {}).get("url") or img_data.get("url", "")
    if url.startswith("data:image"):
        b64_data = url.split(",", 1)[-1]
    else:
        b64_data = url
    raw = base64.b64decode(b64_data)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Image.open(BytesIO(raw)).save(output_path)
    return output_path


def main():
    import argparse
    parser = argparse.ArgumentParser(description="通过 OpenRouter 生图")
    parser.add_argument("prompt", help="提示词")
    parser.add_argument("-i", "--image", help="输入图片（可选）")
    parser.add_argument("-o", "--output", default="output.png", help="输出路径")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="模型 ID")
    args = parser.parse_args()

    try:
        path = generate_image(
            prompt=args.prompt,
            image_path=args.image,
            output_path=args.output,
            model=args.model,
        )
    except (ValueError, RuntimeError) as e:
        print(f"错误: {e}", file=sys.stderr)
        raise SystemExit(1) from e

    if path:
        print(f"已保存: {path}")
    else:
        print("未获取到图片", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
