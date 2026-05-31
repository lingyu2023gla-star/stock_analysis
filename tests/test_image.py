"""
tests/test_image.py
覆盖 core/image.py 的单元测试。
"""

from __future__ import annotations

import io
import os

import pytest

from stock_analyst.core.image import IMAGE_MAX_KB, _compress_to_bytes, load_image


def _make_jpeg_file(path, size_kb: int = 10) -> None:
    """用 Pillow 生成一个真实的 JPEG 文件。"""
    from PIL import Image

    img = Image.new("RGB", (100, 100), color=(128, 64, 32))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    data = buf.getvalue()
    # 如果需要更大的文件，重复填充
    if size_kb > 1:
        # 写一个足够大的文件：用真实 JPEG 头 + 填充
        img_big = Image.new("RGB", (size_kb * 30, size_kb * 30), color=(128, 64, 32))
        buf2 = io.BytesIO()
        img_big.save(buf2, format="JPEG", quality=95)
        data = buf2.getvalue()
    with open(path, "wb") as f:
        f.write(data)


def _make_png_file(path, width: int = 100, height: int = 100) -> None:
    """用 Pillow 生成一个真实的 PNG 文件（含透明通道）。"""
    from PIL import Image

    img = Image.new("RGBA", (width, height), color=(0, 128, 255, 200))
    img.save(path, format="PNG")


# ── load_image 测试 ───────────────────────────────────────

def test_load_image_unsupported_format(tmp_path):
    """不支持的格式（.bmp）应抛出 ValueError。"""
    bmp_file = tmp_path / "chart.bmp"
    bmp_file.write_bytes(b"BM" + b"\x00" * 50)

    with pytest.raises(ValueError, match=r"不支持的图片格式"):
        load_image(str(bmp_file))


def test_load_image_small_jpeg_no_compression(tmp_path):
    """小 JPEG（< IMAGE_MAX_KB）直接返回，media_type 为 image/jpeg。"""
    jpeg_file = tmp_path / "small.jpg"
    _make_jpeg_file(str(jpeg_file), size_kb=5)

    assert os.path.getsize(str(jpeg_file)) <= IMAGE_MAX_KB * 1024

    b64, media_type = load_image(str(jpeg_file))

    assert media_type == "image/jpeg"
    assert isinstance(b64, str)
    assert len(b64) > 0


def test_load_image_png_converts_to_jpeg(tmp_path):
    """PNG 文件应被转码，返回 media_type 为 image/jpeg。"""
    png_file = tmp_path / "chart.png"
    _make_png_file(str(png_file))

    b64, media_type = load_image(str(png_file))

    assert media_type == "image/jpeg"
    assert isinstance(b64, str)
    assert len(b64) > 0


def test_compress_to_bytes_large_image(tmp_path):
    """超大图片压缩后字节数应 <= IMAGE_MAX_KB * 1024。"""
    from PIL import Image

    # 生成一张足够大的图（约 2000x2000 高质量 JPEG，通常 > 800KB）
    large_file = tmp_path / "large.jpg"
    img = Image.new("RGB", (3000, 3000), color=(200, 100, 50))
    # 添加噪点使压缩效果更真实
    import random
    pixels = img.load()
    for x in range(0, 3000, 4):
        for y in range(0, 3000, 4):
            pixels[x, y] = (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
    img.save(str(large_file), format="JPEG", quality=95)

    data, media_type = _compress_to_bytes(str(large_file), max_kb=IMAGE_MAX_KB)

    assert len(data) <= IMAGE_MAX_KB * 1024
    assert media_type == "image/jpeg"