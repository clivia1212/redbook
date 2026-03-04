"""
生图服务：调用生图模型生成图片，保存到 uploads 并登记为素材。
"""
from __future__ import annotations

from pathlib import Path


def generate_and_save(
    prompt: str,
    output_dir: Path,
    image_path: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> str:
    """
    根据提示词和可选参考图生成图片，保存到 output_dir，并登记为素材。
    返回生成图片的完整路径。
    """
    from datetime import datetime

    from gemini_img_gen import generate_image

    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    out_name = f"{ts}_gen.png"
    out_path = str(output_dir / out_name)

    result = generate_image(
        prompt=prompt,
        image_path=image_path,
        output_path=out_path,
        api_key=api_key,
        model=model,
    )
    if not result or not Path(result).exists():
        raise RuntimeError("生图失败，未得到有效图片")

    # 登记为素材
    _register_asset(result, source="ai_generate", prompt=prompt)
    return result


def _register_asset(path: str, source: str = "upload", prompt: str = "", related_id: str = "") -> None:
    """将图片登记到 CMS 素材表。"""
    try:
        from xhs_cms.db import get_session
        from xhs_cms.models import ImageAsset
        from sqlmodel import select

        path_str = str(Path(path).resolve())
        with get_session() as s:
            # 避免重复
            existing = s.exec(
                select(ImageAsset).where(ImageAsset.path == path_str)
            ).first()
            if existing:
                return
            s.add(ImageAsset(
                path=path_str,
                source=source,
                prompt=prompt[:500] if prompt else "",
                related_id=related_id,
            ))
            s.commit()
    except Exception:
        pass  # 表可能不存在，忽略


def register_upload_asset(path: str) -> None:
    """上传成功后登记为素材。"""
    _register_asset(path, source="upload")
