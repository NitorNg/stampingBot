from __future__ import annotations

import io

from PIL import Image

from app.card_designs import CARD_DESIGN_LIST, DEFAULT_DESIGN_ID, resolve_card_design
from app.services.card_renderer import render_stamp_card_png


def _decode_png(raw: bytes) -> Image.Image:
    assert raw.startswith(b"\x89PNG\r\n\x1a\n"), "Output must be a valid PNG"
    img = Image.open(io.BytesIO(raw))
    img.load()
    return img


def test_all_ready_made_designs_render_valid_pngs() -> None:
    for preset in CARD_DESIGN_LIST:
        png_bytes = render_stamp_card_png(
            shop_name=f"{preset.name} Roasters",
            reward_title="Free Oat Latte",
            theme_json={"design_id": preset.id},
            stamps=4,
            stamps_required=10,
            rewards_available=0,
            total_stamps_earned=14,
            status="STAMPED",
            stamps_delta=1,
        )
        img = _decode_png(png_bytes)
        assert img.width == 1080
        assert img.height >= 600
        # Ensure image is not a single flat color
        extrema = img.getextrema()
        assert any(lo != hi for lo, hi in extrema)


def test_reward_earned_rollover_and_multi_stamp_delta() -> None:
    # Rollover to 0 stamps -> renders completed card + celebratory banner
    full_rollover = render_stamp_card_png(
        shop_name="Morning Brew",
        reward_title="Free Espresso",
        theme_json={"design_id": "roastery_cobalt"},
        stamps=0,
        stamps_required=8,
        rewards_available=1,
        total_stamps_earned=8,
        status="REWARD_EARNED",
        stamps_delta=1,
    )
    img_full = _decode_png(full_rollover)
    assert img_full.width == 1080

    # Multi-stamp quest rollover with remainder
    multi_rollover = render_stamp_card_png(
        shop_name="A Very Long Artisanal Specialty Coffee & Bakery Name That Should Truncate",
        reward_title="Any Signature Beverage + Fresh Pastry",
        theme_json={"design_id": "matcha_house"},
        stamps=1,
        stamps_required=5,
        rewards_available=2,
        total_stamps_earned=11,
        status="REWARD_EARNED",
        stamps_delta=2,
    )
    img_multi = _decode_png(multi_rollover)
    assert img_multi.width == 1080


def test_varied_slot_counts_and_legacy_theme_fallback() -> None:
    # Legacy theme_json without design_id falls back cleanly to DEFAULT_DESIGN_ID
    assert resolve_card_design(None).id == DEFAULT_DESIGN_ID
    assert resolve_card_design({"accent_color": "#123456"}).id == DEFAULT_DESIGN_ID
    assert resolve_card_design({"design_id": "nonexistent"}).id == DEFAULT_DESIGN_ID

    heights: list[int] = []
    for required in (5, 8, 10, 15):
        png_bytes = render_stamp_card_png(
            shop_name="Nordic Cup",
            reward_title="Free Pour Over",
            theme_json={"accent_color": "#999999"},
            stamps=min(3, required),
            stamps_required=required,
            rewards_available=0,
            total_stamps_earned=3,
            status="STAMPED",
        )
        img = _decode_png(png_bytes)
        assert img.width == 1080
        heights.append(img.height)

    # More rows -> taller canvas
    assert heights[0] < heights[2] < heights[3]
