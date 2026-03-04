from __future__ import annotations

from pathlib import Path

import httpx

from .models import ImageInfo


async def download_images(
    note_id: str,
    images: list[ImageInfo],
    target_dir: Path,
    timeout_sec: int,
    headers: dict[str, str] | None = None,
) -> list[ImageInfo]:
    target_dir.mkdir(parents=True, exist_ok=True)
    request_headers = headers or {}

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec), headers=request_headers) as client:
        for idx, image in enumerate(images, start=1):
            ext = _guess_ext(image.src)
            filename = f"{note_id}_{idx}{ext}"
            filepath = target_dir / filename
            try:
                resp = await client.get(image.src)
                resp.raise_for_status()
                filepath.write_bytes(resp.content)
                image.filename = filename
                image.local_path = str(filepath.resolve())
            except Exception:
                # 单图片失败不影响整体
                continue
    return images


def _guess_ext(url: str) -> str:
    lower = url.lower()
    if ".png" in lower:
        return ".png"
    if ".webp" in lower:
        return ".webp"
    return ".jpg"

