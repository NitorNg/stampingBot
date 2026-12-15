export type CardDesignId =
  | "espresso_noir"
  | "matcha_house"
  | "oat_minimal"
  | "roastery_cobalt"
  | "berry_bakery"
  | "nordic_slate";

export type StampIconKind = "coffee" | "star" | "heart" | "leaf";

export interface CardDesignPreset {
  id: CardDesignId;
  name: string;
  tagline: string;
  bgColor: string;
  cardColor: string;
  cardBorderColor: string;
  accentColor: string;
  accentTextColor: string;
  textColor: string;
  mutedTextColor: string;
  slotBorderColor: string;
  dividerColor: string;
  stampIcon: StampIconKind;
}

export const DEFAULT_DESIGN_ID: CardDesignId = "espresso_noir";

export const CARD_DESIGN_LIST: readonly CardDesignPreset[] = [
  {
    id: "espresso_noir",
    name: "Espresso Noir",
    tagline: "Deep charcoal & warm terracotta",
    bgColor: "#F8F7F4",
    cardColor: "#141414",
    cardBorderColor: "#262626",
    accentColor: "#E05A2B",
    accentTextColor: "#FFFFFF",
    textColor: "#FFFFFF",
    mutedTextColor: "#A1A1AA",
    slotBorderColor: "#3A3A3F",
    dividerColor: "#2A2A2E",
    stampIcon: "coffee",
  },
  {
    id: "matcha_house",
    name: "Matcha House",
    tagline: "Ceremonial sage & forest ink",
    bgColor: "#F7F9F5",
    cardColor: "#EEF3EA",
    cardBorderColor: "#C7D6BE",
    accentColor: "#2F5D3A",
    accentTextColor: "#FFFFFF",
    textColor: "#1A2E20",
    mutedTextColor: "#4E6A56",
    slotBorderColor: "#B8CBB0",
    dividerColor: "#CFDDC7",
    stampIcon: "leaf",
  },
  {
    id: "oat_minimal",
    name: "Oat Minimal",
    tagline: "Warm paper & roasted umber",
    bgColor: "#FAF8F4",
    cardColor: "#F4EFE6",
    cardBorderColor: "#DDD2C0",
    accentColor: "#6B4423",
    accentTextColor: "#FFFFFF",
    textColor: "#231A14",
    mutedTextColor: "#6E5D50",
    slotBorderColor: "#CFC2AE",
    dividerColor: "#DFD4C3",
    stampIcon: "coffee",
  },
  {
    id: "roastery_cobalt",
    name: "Roastery Cobalt",
    tagline: "Bold cobalt & butter yellow",
    bgColor: "#F5F7FB",
    cardColor: "#1D3A8A",
    cardBorderColor: "#172F72",
    accentColor: "#F5B82E",
    accentTextColor: "#14213D",
    textColor: "#FFFFFF",
    mutedTextColor: "#B8C7F0",
    slotBorderColor: "#4A67B8",
    dividerColor: "#3350A3",
    stampIcon: "star",
  },
  {
    id: "berry_bakery",
    name: "Berry Bakery",
    tagline: "Deep plum & coral rose",
    bgColor: "#FCF7F8",
    cardColor: "#4A192C",
    cardBorderColor: "#3B1322",
    accentColor: "#E85D75",
    accentTextColor: "#FFFFFF",
    textColor: "#FFF7F5",
    mutedTextColor: "#DFB5C2",
    slotBorderColor: "#7A3750",
    dividerColor: "#672A41",
    stampIcon: "heart",
  },
  {
    id: "nordic_slate",
    name: "Nordic Slate",
    tagline: "Crisp white & stark ink",
    bgColor: "#F1F2F4",
    cardColor: "#FFFFFF",
    cardBorderColor: "#111111",
    accentColor: "#111111",
    accentTextColor: "#FFFFFF",
    textColor: "#111111",
    mutedTextColor: "#52525B",
    slotBorderColor: "#C4C4CC",
    dividerColor: "#E4E4E7",
    stampIcon: "coffee",
  },
];

export const CARD_DESIGNS: Record<CardDesignId, CardDesignPreset> = {
  espresso_noir: CARD_DESIGN_LIST[0],
  matcha_house: CARD_DESIGN_LIST[1],
  oat_minimal: CARD_DESIGN_LIST[2],
  roastery_cobalt: CARD_DESIGN_LIST[3],
  berry_bakery: CARD_DESIGN_LIST[4],
  nordic_slate: CARD_DESIGN_LIST[5],
};

export function resolveCardDesign(
  themeJson?: { design_id?: string } | null,
): CardDesignPreset {
  const id = themeJson?.design_id;
  if (id && id in CARD_DESIGNS) {
    return CARD_DESIGNS[id as CardDesignId];
  }
  return CARD_DESIGNS[DEFAULT_DESIGN_ID];
}
