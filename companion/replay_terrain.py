"""Reconstruct the playable surface from the installed map's terrain paint and elevation."""

from struct import unpack_from

from PIL import Image, ImageChops, ImageFilter, ImageStat
from PySide6.QtGui import QImage


def mask_plane(data, width, height, index):
    # Eight 4-bit weight planes. Each runs in 64×64 blocks from the lower left.
    stride = width * height // 2
    start = 64 + index * stride
    strips = Image.frombytes(
        "L", (64, width * height // 64), data[start : start + stride], "raw", "L;4"
    )
    plane = Image.new("L", (width, height))
    row = 0
    for y in range(0, height, 64):
        for x in range(0, width, 64):
            plane.paste(strips.crop((0, row, 64, row + 64)), (x, y))
            row += 64
    return plane


def detailed_tile(archive, info, tile):
    """Use native eight-sample terrain weights and the map's own minimap palette."""
    w, h = info.width, info.height
    left, bottom = info.camera_left, info.camera_bottom
    right, top = info.camera_right, info.camera_top
    if not (
        16 <= w <= 256
        and 16 <= h <= 256
        and w % 8 == h % 8 == 0
        and 0 <= left < right <= w
        and 0 <= bottom < top <= h
    ):
        return None
    masks = archive.read_file("t3TextureMasks") or b""
    heights = archive.read_file("t3SyncHeightMap") or b""
    width, height = w * 8, h * 8
    vertices = (w + 1) * (h + 1)
    if (
        len(masks) != 64 + 4 * width * height
        or unpack_from("<4sI4xII", masks) != (b"MASK", 102, width, height)
        or len(heights) != 64 + 4 * vertices
        or unpack_from("<4sIII", heights) != (b"SMAP", 102, w + 1, h + 1)
    ):
        return None
    crop = (left * 8, bottom * 8, right * 8, top * 8)
    size = ((right - left) * 8, (top - bottom) * 8)
    raw = tile.convertToFormat(QImage.Format.Format_RGBA8888)
    base = Image.frombytes("RGBA", raw.size().toTuple(), bytes(raw.constBits())).convert("RGB")
    land = base.convert("L").point(lambda x: 255 if x > 4 else 0)
    surface = Image.new("RGB", size)
    coverage = Image.new("L", size)
    for i in range(8):
        mask = (
            mask_plane(masks, width, height, i)
            .crop(crop)
            .transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        )
        coverage = ImageChops.add(coverage, mask)
        # Sample only cells dominated by this material, excluding black space off the map.
        weight = mask.resize(base.size, Image.Resampling.BOX)
        sample = ImageChops.multiply(weight.point(lambda x: 255 if x >= 128 else 0), land)
        if not sample.getbbox():
            sample = ImageChops.multiply(weight, land)
            if not sample.getbbox():
                continue
        color = ImageStat.Stat(base, sample).median
        mask.putpalette([round(v * c / 255) for v in range(256) for c in color])
        surface = ImageChops.add(surface, mask.convert("RGB"))
    if coverage.getextrema()[0] < 255:
        return None

    # Height samples sit at tile corners. Align them with the same crop before shading ramps.
    grid = Image.new("L", (w + 1, h + 1))
    grid.putdata(unpack_from(f"<{vertices}i", heights, 64), scale=1 / 1024)
    box = (left + 0.5, bottom + 0.5, right + 0.5, top + 0.5)
    relief = grid.resize(size, Image.Resampling.BICUBIC, box=box).transpose(
        Image.Transpose.FLIP_TOP_BOTTOM
    )
    light = relief.filter(ImageFilter.Kernel((3, 3), [0, -1, -1, 1, 0, -1, 1, 1, 0], 2, 128))
    slope = ImageChops.subtract(
        relief.filter(ImageFilter.MaxFilter(3)), relief.filter(ImageFilter.MinFilter(3))
    )
    shade = ImageChops.subtract(light, slope.point(lambda x: min(48, x * 2)))
    surface = ImageChops.add(surface, shade.convert("RGB"), 1, -128)
    surface = ImageChops.multiply(
        surface, land.resize(size, Image.Resampling.BILINEAR).convert("RGB")
    )
    surface = Image.blend(surface, base.resize(size, Image.Resampling.BICUBIC), 0.30)
    return QImage(surface.tobytes(), *size, size[0] * 3, QImage.Format.Format_RGB888).copy()
