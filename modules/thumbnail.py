"""
modules/thumbnail.py
Генерация YouTube thumbnail через Pillow.
Размер: 1280x720, стиль: тёмный фон, стоковое фото, крупный текст.
"""

import logging
import os
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config

logger = logging.getLogger(__name__)

# Цвета
COLOR_BG = (10, 10, 15)           # почти чёрный
COLOR_OVERLAY = (0, 0, 0, 180)    # полупрозрачный чёрный оверлей
COLOR_RED = (220, 30, 30)         # кроваво-красный
COLOR_WHITE = (255, 255, 255)
COLOR_YELLOW = (255, 215, 0)
COLOR_GRAY = (180, 180, 180)

# Шрифты (fallback если не найдены кастомные)
FONT_PATHS_PRIMARY = [
    # Windows пути
    r"C:\Windows\Fonts\Impact.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    # Linux пути (для разработки)
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
]

FONT_PATHS_SUBTITLE = [
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _get_font(size: int, bold: bool = True):
    """Загружает шрифт нужного размера. Fallback на дефолтный Pillow шрифт."""
    try:
        from PIL import ImageFont
    except ImportError:
        raise ImportError("Pillow not installed: pip install Pillow")

    font_paths = FONT_PATHS_PRIMARY if bold else FONT_PATHS_SUBTITLE

    # Сначала ищем в assets/fonts
    assets_fonts = list(config.FONTS_DIR.glob("*.ttf")) + list(config.FONTS_DIR.glob("*.otf"))
    for fp in assets_fonts:
        try:
            return ImageFont.truetype(str(fp), size)
        except Exception:
            pass

    # Ищем системные шрифты
    for fp in font_paths:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue

    # Дефолтный шрифт (маленький, но хоть что-то)
    logger.warning(f"[Thumbnail] No TTF font found, using default PIL font (size will be fixed)")
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def _wrap_text(text: str, font, max_width: int, draw) -> list[str]:
    """Разбивает текст на строки не шире max_width."""
    words = text.split()
    lines = []
    current_line = ""

    for word in words:
        test_line = f"{current_line} {word}".strip()
        try:
            bbox = draw.textbbox((0, 0), test_line, font=font)
            w = bbox[2] - bbox[0]
        except Exception:
            w = len(test_line) * (font.size if hasattr(font, "size") else 12)

        if w <= max_width:
            current_line = test_line
        else:
            if current_line:
                lines.append(current_line)
            current_line = word

    if current_line:
        lines.append(current_line)

    return lines


def _draw_text_with_outline(
    draw,
    pos: tuple,
    text: str,
    font,
    fill: tuple,
    outline_color: tuple = (0, 0, 0),
    outline_width: int = 3,
    anchor: str = "mm",
):
    """Рисует текст с обводкой."""
    x, y = pos
    # Обводка
    for dx in range(-outline_width, outline_width + 1):
        for dy in range(-outline_width, outline_width + 1):
            if dx == 0 and dy == 0:
                continue
            draw.text((x + dx, y + dy), text, font=font, fill=outline_color, anchor=anchor)
    # Основной текст
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def create_thumbnail(
    title: str,
    output_path: str,
    photo_path: Optional[str] = None,
    subtitle: str = "",
    topic: str = "",
    width: int = None,
    height: int = None,
) -> str:
    """
    Создаёт YouTube thumbnail.

    Layout:
    - Тёмный фон (gradient)
    - Стоковое фото (правая половина, с fade-to-black слева)
    - "TRUE CRIME" лейбл сверху-слева (красный)
    - Основной заголовок (белый/жёлтый, крупный)
    - Опциональный подзаголовок снизу

    Args:
        title: основной заголовок (ALL CAPS рекомендуется)
        output_path: путь для сохранения JPG
        photo_path: путь к стоковому фото (опционально)
        subtitle: подзаголовок
        topic: тема (для дополнительного контекста)
        width: ширина (default 1280)
        height: высота (default 720)

    Returns:
        Путь к thumbnail
    """
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageEnhance
    except ImportError:
        raise ImportError("Pillow not installed: pip install Pillow")

    w = width or config.THUMBNAIL_WIDTH
    h = height or config.THUMBNAIL_HEIGHT

    logger.info(f"[Thumbnail] Creating {w}x{h} thumbnail: '{title}'")

    # ── Базовый холст ────────────────────────────────────────
    img = Image.new("RGB", (w, h), color=COLOR_BG)
    draw = ImageDraw.Draw(img)

    # Градиент фона (тёмный слева, чуть светлее справа)
    for x in range(w):
        factor = x / w
        r = int(COLOR_BG[0] + factor * 30)
        g = int(COLOR_BG[1] + factor * 25)
        b = int(COLOR_BG[2] + factor * 40)
        for y in range(h):
            draw.point((x, y), fill=(r, g, b))

    # ── Стоковое фото (правая часть) ─────────────────────────
    if photo_path and os.path.exists(photo_path):
        try:
            photo = Image.open(photo_path).convert("RGB")

            # Масштабируем фото на всю высоту
            photo_ratio = photo.width / photo.height
            photo_h = h
            photo_w = int(photo_h * photo_ratio)

            if photo_w < w // 2:
                photo_w = w // 2
                photo_h = int(photo_w / photo_ratio)

            photo = photo.resize((photo_w, photo_h), Image.LANCZOS)

            # Размещаем справа
            photo_x = w - photo_w
            if photo_x < 0:
                # Обрезаем
                crop_start = abs(photo_x)
                photo = photo.crop((crop_start, 0, photo_w, photo_h))
                photo_x = 0

            # Приглушаем яркость для драматического эффекта
            enhancer = ImageEnhance.Brightness(photo)
            photo = enhancer.enhance(0.65)

            # Накладываем фото
            img.paste(photo, (max(0, photo_x), 0))
            draw = ImageDraw.Draw(img)  # пересоздаём draw

            # Градиент затемнения слева (fade-to-black)
            gradient_overlay = Image.new("RGBA", (w // 2 + 100, h), (0, 0, 0, 0))
            gd = ImageDraw.Draw(gradient_overlay)
            for x in range(gradient_overlay.width):
                alpha = int(255 * (1 - x / gradient_overlay.width) ** 0.7)
                alpha = min(255, max(0, alpha))
                gd.line([(x, 0), (x, h)], fill=(0, 0, 0, alpha))

            # Конвертируем img в RGBA для composite
            img_rgba = img.convert("RGBA")
            img_rgba.paste(gradient_overlay, (0, 0), gradient_overlay)
            img = img_rgba.convert("RGB")
            draw = ImageDraw.Draw(img)

            logger.debug(f"[Thumbnail] Photo applied: {photo_path}")
        except Exception as e:
            logger.warning(f"[Thumbnail] Failed to apply photo: {e}")
            draw = ImageDraw.Draw(img)

    # ── Декоративные элементы ────────────────────────────────
    # Горизонтальная линия сверху (красная)
    line_h = 8
    draw.rectangle([(0, 0), (w, line_h)], fill=COLOR_RED)
    draw.rectangle([(0, h - line_h), (w, h)], fill=COLOR_RED)

    # ── "TRUE CRIME" лейбл ───────────────────────────────────
    label_font = _get_font(36, bold=True)
    label_text = "TRUE CRIME"
    label_bg_pad = 12

    try:
        bbox = draw.textbbox((0, 0), label_text, font=label_font)
        lw, lh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        lw, lh = 200, 40

    label_x, label_y = 50, 40
    # Фон лейбла
    draw.rectangle(
        [(label_x - label_bg_pad, label_y - label_bg_pad // 2),
         (label_x + lw + label_bg_pad, label_y + lh + label_bg_pad // 2)],
        fill=COLOR_RED,
    )
    draw.text((label_x, label_y), label_text, font=label_font, fill=COLOR_WHITE)

    # ── Основной заголовок ───────────────────────────────────
    title_upper = title.upper()

    # Подбираем размер шрифта
    title_font_size = 110
    max_title_width = int(w * 0.62)  # занимает 62% ширины

    while title_font_size > 40:
        title_font = _get_font(title_font_size, bold=True)
        # Проверяем, влезают ли все слова
        test_lines = _wrap_text(title_upper, title_font, max_title_width, draw)
        if len(test_lines) <= 3:
            break
        title_font_size -= 8

    title_font = _get_font(title_font_size, bold=True)
    title_lines = _wrap_text(title_upper, title_font, max_title_width, draw)

    # Вычисляем высоту блока заголовка
    line_spacing = int(title_font_size * 1.15)
    total_title_height = len(title_lines) * line_spacing

    # Позиция: центр вертикально, левее центра
    title_start_y = (h - total_title_height) // 2 - 20
    title_x = 60

    for i, line in enumerate(title_lines):
        y = title_start_y + i * line_spacing
        _draw_text_with_outline(
            draw,
            (title_x, y),
            line,
            font=title_font,
            fill=COLOR_WHITE if i == 0 else COLOR_YELLOW,
            outline_color=(0, 0, 0),
            outline_width=4,
            anchor="lm",
        )

    # ── Подзаголовок ─────────────────────────────────────────
    if subtitle:
        sub_font = _get_font(38, bold=False)
        sub_y = title_start_y + total_title_height + 25
        _draw_text_with_outline(
            draw,
            (title_x, sub_y),
            subtitle[:60],
            font=sub_font,
            fill=COLOR_GRAY,
            outline_color=(0, 0, 0),
            outline_width=2,
            anchor="lm",
        )

    # ── "WATCH TILL THE END" снизу ───────────────────────────
    watch_font = _get_font(32, bold=True)
    watch_text = "▶ WATCH TILL THE END"
    watch_y = h - 55
    _draw_text_with_outline(
        draw,
        (title_x, watch_y),
        watch_text,
        font=watch_font,
        fill=COLOR_YELLOW,
        outline_color=(0, 0, 0),
        outline_width=2,
        anchor="lm",
    )

    # ── Сохраняем ────────────────────────────────────────────
    # Конвертируем в RGB если нужно
    if img.mode != "RGB":
        img = img.convert("RGB")

    img.save(output_path, "JPEG", quality=95, optimize=True)
    logger.info(f"[Thumbnail] Saved: {output_path} ({w}x{h})")

    return output_path
