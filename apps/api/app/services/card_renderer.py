from __future__ import annotations

import io
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.card_designs import resolve_card_design

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return (17, 17, 17, alpha)
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
        alpha,
    )


@lru_cache(maxsize=32)
def _load_font(size: int, *, weight: str = "regular") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[Path] = []
    if weight == "bold":
        candidates.extend(
            [
                FONTS_DIR / "Inter-Bold.ttf",
                FONTS_DIR / "DejaVuSans-Bold.ttf",
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
                Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            ]
        )
    elif weight == "mono":
        candidates.extend(
            [
                FONTS_DIR / "JetBrainsMono-Bold.ttf",
                FONTS_DIR / "DejaVuSansMono-Bold.ttf",
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"),
                Path("/System/Library/Fonts/Supplemental/Courier New Bold.ttf"),
            ]
        )
    else:
        candidates.extend(
            [
                FONTS_DIR / "Inter-Regular.ttf",
                FONTS_DIR / "DejaVuSans.ttf",
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
            ]
        )

    for font_path in candidates:
        if font_path.is_file():
            try:
                return ImageFont.truetype(str(font_path), size=size)
            except OSError:
                continue

    return ImageFont.load_default(size=size)


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    if not text:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "..."
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        candidate = text[:mid].rstrip() + ellipsis
        if draw.textlength(candidate, font=font) <= max_width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis if low > 0 else ellipsis


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = cx - tw / 2 - bbox[0]
    y = cy - th / 2 - bbox[1]
    draw.text((x, y), text, font=font, fill=fill)


@lru_cache(maxsize=64)
def _render_stamp_icon(
    icon: str,
    size: int,
    fg_rgba: tuple[int, int, int, int],
) -> Image.Image:
    """Render an anti-aliased flat stamp icon at 4x supersampling."""
    scale = 4
    s = size * scale
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)

    if icon == "star":
        cx, cy = s * 0.5, s * 0.52
        outer_r = s * 0.43
        inner_r = s * 0.195
        pts: list[tuple[float, float]] = []
        for i in range(10):
            angle = -math.pi / 2 + i * (math.pi / 5)
            r = outer_r if i % 2 == 0 else inner_r
            pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
        d.polygon(pts, fill=fg_rgba)

    elif icon == "heart":
        raw_pts: list[tuple[float, float]] = []
        steps = 72
        for i in range(steps):
            t = (2 * math.pi * i) / steps
            hx = 16 * (math.sin(t) ** 3)
            hy = -(
                13 * math.cos(t)
                - 5 * math.cos(2 * t)
                - 2 * math.cos(3 * t)
                - math.cos(4 * t)
            )
            raw_pts.append((hx, hy))
        xs = [p[0] for p in raw_pts]
        ys = [p[1] for p in raw_pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span = max(max_x - min_x, max_y - min_y)
        margin = s * 0.11
        usable = s - 2 * margin
        ox = (usable - (max_x - min_x) / span * usable) / 2
        oy = (usable - (max_y - min_y) / span * usable) / 2
        pts = [
            (
                margin + ox + (x - min_x) / span * usable,
                margin + oy + (y - min_y) / span * usable,
            )
            for x, y in raw_pts
        ]
        d.polygon(pts, fill=fg_rgba)

    elif icon == "leaf":
        # Smooth flat diagonal tea leaf with stem cut
        pts = []
        p0 = (s * 0.18, s * 0.80)
        p1 = (s * 0.84, s * 0.16)
        ctrl_top = (s * 0.18, s * 0.22)
        ctrl_bot = (s * 0.80, s * 0.82)
        n = 28
        for i in range(n + 1):
            t = i / n
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * ctrl_top[0] + t**2 * p1[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * ctrl_top[1] + t**2 * p1[1]
            pts.append((x, y))
        for i in range(n + 1):
            t = i / n
            x = (1 - t) ** 2 * p1[0] + 2 * (1 - t) * t * ctrl_bot[0] + t**2 * p0[0]
            y = (1 - t) ** 2 * p1[1] + 2 * (1 - t) * t * ctrl_bot[1] + t**2 * p0[1]
            pts.append((x, y))
        d.polygon(pts, fill=fg_rgba)
        # Stem extending slightly to bottom-left
        d.line(
            [(s * 0.14, s * 0.86), (s * 0.56, s * 0.44)],
            fill=(0, 0, 0, 0),
            width=max(2, int(s * 0.055)),
        )
        d.line(
            [(s * 0.14, s * 0.86), (s * 0.26, s * 0.74)],
            fill=fg_rgba,
            width=max(2, int(s * 0.075)),
        )

    else:
        # Default: crisp minimalist flat coffee cup + handle + saucer
        cup_left = s * 0.15
        cup_right = s * 0.67
        cup_top = s * 0.22
        cup_bottom = s * 0.71
        cup_radius = s * 0.15

        d.rounded_rectangle(
            [cup_left, cup_top, cup_right, cup_bottom],
            radius=cup_radius,
            fill=fg_rgba,
        )
        # Square off the top corners of the cup rim
        d.rectangle(
            [cup_left, cup_top, cup_right, cup_top + cup_radius],
            fill=fg_rgba,
        )
        # Cup handle
        handle_w = max(4, int(s * 0.075))
        d.rounded_rectangle(
            [cup_right - handle_w, s * 0.30, s * 0.86, s * 0.58],
            radius=s * 0.12,
            outline=fg_rgba,
            width=handle_w,
        )
        # Flat saucer bar
        d.rounded_rectangle(
            [s * 0.13, s * 0.78, s * 0.70, s * 0.87],
            radius=s * 0.045,
            fill=fg_rgba,
        )

    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def render_stamp_card_png(
    *,
    shop_name: str,
    reward_title: str,
    theme_json: dict[str, Any] | None,
    stamps: int,
    stamps_required: int,
    rewards_available: int,
    total_stamps_earned: int,
    status: str,
    stamps_delta: int = 1,
) -> bytes:
    """Render a strictly flat, 2x retina loyalty stamp card PNG in memory."""
    preset = resolve_card_design(theme_json)

    bg_rgba = _hex_to_rgba(preset.bg_color)
    card_rgba = _hex_to_rgba(preset.card_color)
    card_border_rgba = _hex_to_rgba(preset.card_border_color)
    accent_rgba = _hex_to_rgba(preset.accent_color)
    accent_text_rgba = _hex_to_rgba(preset.accent_text_color)
    text_rgba = _hex_to_rgba(preset.text_color)
    muted_rgba = _hex_to_rgba(preset.muted_text_color)
    slot_border_rgba = _hex_to_rgba(preset.slot_border_color)
    divider_rgba = _hex_to_rgba(preset.divider_color)

    total_slots = max(1, stamps_required)
    show_full_card = status == "REWARD_EARNED" and stamps == 0
    display_filled = total_slots if show_full_card else max(0, min(stamps, total_slots))
    remaining = max(0, total_slots - min(stamps, total_slots))

    delta = max(1, stamps_delta)
    highlight_count = min(delta, display_filled)
    newest_start_idx = max(0, display_filled - highlight_count)

    # Grid layout matching StampCard.tsx
    if total_slots <= 5:
        cols = 5
    elif total_slots <= 8:
        cols = 4
    else:
        cols = 5
    rows = math.ceil(total_slots / cols)

    width = 1080
    outer_pad = 44
    card_x0 = outer_pad
    card_x1 = width - outer_pad
    card_pad_x = 52
    card_pad_y = 48
    content_x0 = card_x0 + card_pad_x
    content_x1 = card_x1 - card_pad_x
    content_w = content_x1 - content_x0

    header_h = 96
    banner_gap = 28 if status == "REWARD_EARNED" else 0
    banner_h = 62 if status == "REWARD_EARNED" else 0
    grid_top_gap = 40
    slot_gap = 24 if rows <= 3 else 18
    slot_size = min(148, (content_w - slot_gap * (cols - 1)) // cols)
    grid_h = rows * slot_size + max(0, rows - 1) * slot_gap
    footer_top_gap = 44
    footer_h = 56

    card_h = (
        card_pad_y
        + header_h
        + banner_gap
        + banner_h
        + grid_top_gap
        + grid_h
        + footer_top_gap
        + footer_h
        + card_pad_y
    )
    height = card_h + outer_pad * 2

    img = Image.new("RGBA", (width, height), bg_rgba)
    draw = ImageDraw.Draw(img)

    # Flat rounded card container
    card_y0 = outer_pad
    card_y1 = height - outer_pad
    draw.rounded_rectangle(
        [card_x0, card_y0, card_x1, card_y1],
        radius=36,
        fill=card_rgba,
        outline=card_border_rgba,
        width=3,
    )

    # Fonts
    font_monogram = _load_font(34, weight="bold")
    font_title = _load_font(38, weight="bold")
    font_subtitle = _load_font(23, weight="regular")
    font_counter = _load_font(42, weight="mono")
    font_counter_label = _load_font(17, weight="bold")
    font_banner = _load_font(22, weight="bold")
    font_slot_num = _load_font(26 if slot_size >= 110 else 20, weight="mono")
    font_new_pill = _load_font(14, weight="bold")
    font_footer = _load_font(22, weight="regular")
    font_footer_pill = _load_font(19, weight="bold")

    # ------------------------------------------------------------------
    # Header
    # ------------------------------------------------------------------
    header_y = card_y0 + card_pad_y
    badge_size = 86
    draw.rounded_rectangle(
        [content_x0, header_y + 5, content_x0 + badge_size, header_y + 5 + badge_size],
        radius=20,
        fill=accent_rgba,
    )
    monogram = (shop_name.strip()[:2] or "CF").upper()
    _draw_centered_text(
        draw,
        content_x0 + badge_size / 2,
        header_y + 5 + badge_size / 2,
        monogram,
        font_monogram,
        accent_text_rgba,
    )

    # Right counter block
    counter_text = f"{display_filled}/{total_slots}"
    counter_w = draw.textlength(counter_text, font=font_counter)
    counter_label = "COMPLETE" if show_full_card else "STAMPS"
    label_w = draw.textlength(counter_label, font=font_counter_label)
    right_block_w = int(max(counter_w, label_w)) + 20

    draw.text(
        (content_x1 - counter_w, header_y + 4),
        counter_text,
        font=font_counter,
        fill=text_rgba,
    )
    draw.text(
        (content_x1 - label_w, header_y + 58),
        counter_label,
        font=font_counter_label,
        fill=accent_rgba if show_full_card else muted_rgba,
    )

    # Shop name + reward title
    title_x = content_x0 + badge_size + 26
    title_max_w = max(120, content_x1 - right_block_w - title_x - 16)
    safe_shop_name = _truncate_text(draw, shop_name.strip() or "Cafe Loyalty", font_title, title_max_w)
    safe_reward = _truncate_text(draw, reward_title.strip() or "Free Coffee", font_subtitle, title_max_w)
    draw.text((title_x, header_y + 8), safe_shop_name, font=font_title, fill=text_rgba)
    draw.text((title_x, header_y + 58), safe_reward, font=font_subtitle, fill=muted_rgba)

    cursor_y = header_y + header_h

    # ------------------------------------------------------------------
    # Reward Earned Banner (if triggered)
    # ------------------------------------------------------------------
    if status == "REWARD_EARNED":
        cursor_y += banner_gap
        draw.rounded_rectangle(
            [content_x0, cursor_y, content_x1, cursor_y + banner_h],
            radius=18,
            fill=accent_rgba,
        )
        banner_msg = _truncate_text(
            draw,
            f"REWARD UNLOCKED  ·  {reward_title} ready to redeem!",
            font_banner,
            content_w - 40,
        )
        _draw_centered_text(
            draw,
            content_x0 + content_w / 2,
            cursor_y + banner_h / 2,
            banner_msg,
            font_banner,
            accent_text_rgba,
        )
        cursor_y += banner_h

    # ------------------------------------------------------------------
    # Stamp Grid
    # ------------------------------------------------------------------
    cursor_y += grid_top_gap
    grid_w = cols * slot_size + max(0, cols - 1) * slot_gap
    grid_x0 = content_x0 + (content_w - grid_w) // 2
    slot_radius = max(18, slot_size // 5)
    icon_size = max(32, int(slot_size * 0.50))
    icon_img = _render_stamp_icon(preset.stamp_icon, icon_size, accent_text_rgba)

    for idx in range(total_slots):
        r = idx // cols
        c = idx % cols
        sx0 = grid_x0 + c * (slot_size + slot_gap)
        sy0 = cursor_y + r * (slot_size + slot_gap)
        sx1 = sx0 + slot_size
        sy1 = sy0 + slot_size

        is_filled = idx < display_filled
        is_newest = is_filled and idx >= newest_start_idx

        if is_filled:
            if is_newest:
                # Crisp flat highlight ring around newly added stamp(s)
                ring_pad = 6
                draw.rounded_rectangle(
                    [sx0 - ring_pad, sy0 - ring_pad, sx1 + ring_pad, sy1 + ring_pad],
                    radius=slot_radius + 4,
                    outline=text_rgba,
                    width=3,
                )

            draw.rounded_rectangle(
                [sx0, sy0, sx1, sy1],
                radius=slot_radius,
                fill=accent_rgba,
            )
            ix = sx0 + (slot_size - icon_size) // 2
            iy = sy0 + (slot_size - icon_size) // 2
            img.alpha_composite(icon_img, (ix, iy))

            if is_newest and slot_size >= 96:
                pill_w, pill_h = 54, 24
                px1 = sx1 + 4
                px0 = px1 - pill_w
                py0 = sy0 - 10
                py1 = py0 + pill_h
                draw.rounded_rectangle(
                    [px0, py0, px1, py1],
                    radius=12,
                    fill=text_rgba,
                    outline=card_rgba,
                    width=2,
                )
                _draw_centered_text(
                    draw,
                    (px0 + px1) / 2,
                    (py0 + py1) / 2,
                    "NEW",
                    font_new_pill,
                    card_rgba,
                )
        else:
            draw.rounded_rectangle(
                [sx0, sy0, sx1, sy1],
                radius=slot_radius,
                fill=card_rgba,
                outline=slot_border_rgba,
                width=3,
            )
            _draw_centered_text(
                draw,
                (sx0 + sx1) / 2,
                (sy0 + sy1) / 2,
                str(idx + 1),
                font_slot_num,
                muted_rgba,
            )

    cursor_y += grid_h

    # ------------------------------------------------------------------
    # Footer
    # ------------------------------------------------------------------
    divider_y = cursor_y + footer_top_gap
    draw.rectangle([content_x0, divider_y, content_x1, divider_y + 2], fill=divider_rgba)

    footer_cy = divider_y + 2 + footer_h / 2 + 6
    delta_label = f"+{delta} STAMP" if delta == 1 else f"+{delta} STAMPS"
    pill_text_w = int(draw.textlength(delta_label, font=font_footer_pill))
    pill_w = pill_text_w + 32
    pill_h = 40
    pill_x1 = content_x1
    pill_x0 = pill_x1 - pill_w
    pill_y0 = int(footer_cy - pill_h / 2)
    draw.rounded_rectangle(
        [pill_x0, pill_y0, pill_x1, pill_y0 + pill_h],
        radius=12,
        fill=accent_rgba,
    )
    _draw_centered_text(
        draw,
        (pill_x0 + pill_x1) / 2,
        footer_cy,
        delta_label,
        font_footer_pill,
        accent_text_rgba,
    )

    total_label = f"Total: {total_stamps_earned}"
    total_w = int(draw.textlength(total_label, font=font_footer))
    total_x = pill_x0 - total_w - 22
    bbox_total = draw.textbbox((0, 0), total_label, font=font_footer)
    draw.text(
        (total_x, footer_cy - (bbox_total[3] - bbox_total[1]) / 2 - bbox_total[1]),
        total_label,
        font=font_footer,
        fill=muted_rgba,
    )

    if rewards_available > 0:
        plural = "s" if rewards_available != 1 else ""
        left_summary = f"{rewards_available} free reward{plural} ready"
    else:
        plural = "s" if remaining != 1 else ""
        left_summary = f"{remaining} more stamp{plural} for {reward_title}"

    max_summary_w = max(120, total_x - content_x0 - 20)
    safe_summary = _truncate_text(draw, left_summary, font_footer, max_summary_w)
    bbox_summary = draw.textbbox((0, 0), safe_summary, font=font_footer)
    draw.text(
        (content_x0, footer_cy - (bbox_summary[3] - bbox_summary[1]) / 2 - bbox_summary[1]),
        safe_summary,
        font=font_footer,
        fill=text_rgba if rewards_available > 0 else muted_rgba,
    )

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
