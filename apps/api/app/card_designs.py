from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

CardDesignId = Literal[
    "espresso_noir",
    "matcha_house",
    "oat_minimal",
    "roastery_cobalt",
    "berry_bakery",
    "nordic_slate",
]

DEFAULT_DESIGN_ID: CardDesignId = "espresso_noir"


@dataclass(frozen=True, slots=True)
class CardDesignPreset:
    id: CardDesignId
    name: str
    tagline: str
    bg_color: str
    card_color: str
    card_border_color: str
    accent_color: str
    accent_text_color: str
    text_color: str
    muted_text_color: str
    slot_border_color: str
    divider_color: str
    stamp_icon: Literal["coffee", "star", "heart", "leaf"]


CARD_DESIGN_LIST: tuple[CardDesignPreset, ...] = (
    CardDesignPreset(
        id="espresso_noir",
        name="Espresso Noir",
        tagline="Deep charcoal & warm terracotta",
        bg_color="#F8F7F4",
        card_color="#141414",
        card_border_color="#262626",
        accent_color="#E05A2B",
        accent_text_color="#FFFFFF",
        text_color="#FFFFFF",
        muted_text_color="#A1A1AA",
        slot_border_color="#3A3A3F",
        divider_color="#2A2A2E",
        stamp_icon="coffee",
    ),
    CardDesignPreset(
        id="matcha_house",
        name="Matcha House",
        tagline="Ceremonial sage & forest ink",
        bg_color="#F7F9F5",
        card_color="#EEF3EA",
        card_border_color="#C7D6BE",
        accent_color="#2F5D3A",
        accent_text_color="#FFFFFF",
        text_color="#1A2E20",
        muted_text_color="#4E6A56",
        slot_border_color="#B8CBB0",
        divider_color="#CFDDC7",
        stamp_icon="leaf",
    ),
    CardDesignPreset(
        id="oat_minimal",
        name="Oat Minimal",
        tagline="Warm paper & roasted umber",
        bg_color="#FAF8F4",
        card_color="#F4EFE6",
        card_border_color="#DDD2C0",
        accent_color="#6B4423",
        accent_text_color="#FFFFFF",
        text_color="#231A14",
        muted_text_color="#6E5D50",
        slot_border_color="#CFC2AE",
        divider_color="#DFD4C3",
        stamp_icon="coffee",
    ),
    CardDesignPreset(
        id="roastery_cobalt",
        name="Roastery Cobalt",
        tagline="Bold cobalt & butter yellow",
        bg_color="#F5F7FB",
        card_color="#1D3A8A",
        card_border_color="#172F72",
        accent_color="#F5B82E",
        accent_text_color="#14213D",
        text_color="#FFFFFF",
        muted_text_color="#B8C7F0",
        slot_border_color="#4A67B8",
        divider_color="#3350A3",
        stamp_icon="star",
    ),
    CardDesignPreset(
        id="berry_bakery",
        name="Berry Bakery",
        tagline="Deep plum & coral rose",
        bg_color="#FCF7F8",
        card_color="#4A192C",
        card_border_color="#3B1322",
        accent_color="#E85D75",
        accent_text_color="#FFFFFF",
        text_color="#FFF7F5",
        muted_text_color="#DFB5C2",
        slot_border_color="#7A3750",
        divider_color="#672A41",
        stamp_icon="heart",
    ),
    CardDesignPreset(
        id="nordic_slate",
        name="Nordic Slate",
        tagline="Crisp white & stark ink",
        bg_color="#F1F2F4",
        card_color="#FFFFFF",
        card_border_color="#111111",
        accent_color="#111111",
        accent_text_color="#FFFFFF",
        text_color="#111111",
        muted_text_color="#52525B",
        slot_border_color="#C4C4CC",
        divider_color="#E4E4E7",
        stamp_icon="coffee",
    ),
)

CARD_DESIGNS: dict[str, CardDesignPreset] = {preset.id: preset for preset in CARD_DESIGN_LIST}


def resolve_card_design(theme_json: dict[str, Any] | None) -> CardDesignPreset:
    if isinstance(theme_json, dict):
        raw_id = theme_json.get("design_id")
        if isinstance(raw_id, str) and raw_id in CARD_DESIGNS:
            return CARD_DESIGNS[raw_id]
    return CARD_DESIGNS[DEFAULT_DESIGN_ID]


def design_to_theme_json(design_id: str) -> dict[str, Any]:
    preset = CARD_DESIGNS.get(design_id, CARD_DESIGNS[DEFAULT_DESIGN_ID])
    return {
        "design_id": preset.id,
        "bg_color": preset.bg_color,
        "card_color": preset.card_color,
        "accent_color": preset.accent_color,
        "text_color": preset.text_color,
        "stamp_icon": preset.stamp_icon,
        "logo_url": None,
    }
