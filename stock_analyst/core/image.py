"""
core/image.py
图片加载与压缩工具，供 analyzer.py 调用。
"""

from __future__ import annotations

import base64
import io
import os

IMAGE_MAX_KB = 220

SUPPORTED_FORMATS: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _compress_to_bytes(image_path: str, max_kb: int = IMAGE_MAX_KB) -> tuple[bytes, str]:
    """
    将图片压缩到 max_kb 以内，返回 (压缩后字节, media_type)。

    - PNG / GIF / WEBP 或含透明通道的图片先转为 JPEG 再压缩
    - 已经足够小的 JPEG 直接原样返回，不损失质量

    Args:
        image_path: 图片文件路径。
        max_kb: 目标大小上限（KB）。

    Returns:
        (bytes, media_type) 元组。
    """
    try:
        from PIL import Image
    except ImportError:
        raise ImportError("请安装 Pillow：pip install Pillow")

    ext = os.path.splitext(image_path)[1].lower()
    media_type = SUPPORTED_FORMATS.get(ext, "image/jpeg")

    with Image.open(image_path) as img:
        # 统一转 RGB，避免 PNG 透明通道在 JPEG 编码时报错
        if img.mode in ("RGBA", "P", "LA"):
            img = img.convert("RGB")
            media_type = "image/jpeg"  # 转码后按 JPEG 上传

        original_size = os.path.getsize(image_path)

        # 不需要压缩：原始文件已在限制内且不是需要转码的格式
        if original_size <= max_kb * 1024 and media_type not in ("image/png", "image/gif", "image/webp"):
            with open(image_path, "rb") as f:
                return f.read(), media_type

        # 需要压缩：从高质量开始逐步降低
        for quality in (85, 75, 60, 45, 30):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            size_kb = buf.tell() / 1024
            if size_kb <= max_kb:
                print(f"             压缩完成：{original_size/1024:.1f} KB → {size_kb:.1f} KB（quality={quality}）")
                return buf.getvalue(), "image/jpeg"

        # 仍超限：等比缩小分辨率后再压缩
        scale = (max_kb * 1024 / original_size) ** 0.5
        new_size = (int(img.width * scale), int(img.height * scale))
        img = img.resize(new_size, Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=30, optimize=True)
        size_kb = buf.tell() / 1024
        print(f"             缩放压缩：{original_size/1024:.1f} KB → {size_kb:.1f} KB（分辨率 {new_size}）")
        return buf.getvalue(), "image/jpeg"


def load_image(image_path: str) -> tuple[str, str]:
    """
    读取图片，必要时压缩，返回 (base64字符串, media_type)。

    Args:
        image_path: 图片文件路径。

    Returns:
        (base64编码字符串, media_type) 元组。

    Raises:
        ValueError: 文件扩展名不在 SUPPORTED_FORMATS 中。
    """
    ext = os.path.splitext(image_path)[1].lower()
    if ext not in SUPPORTED_FORMATS:
        raise ValueError(f"不支持的图片格式: {ext}，支持: {list(SUPPORTED_FORMATS.keys())}")

    image_bytes, media_type = _compress_to_bytes(image_path)
    image_data = base64.standard_b64encode(image_bytes).decode("utf-8")
    return image_data, media_type