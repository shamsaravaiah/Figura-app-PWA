"""Pydantic GarmentTags schema matching PRD tag groups (v1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Category = Literal[
    "top",
    "bottom",
    "dress",
    "outerwear",
    "footwear",
    "bag",
    "accessory",
    "jewellery",
    "swimwear",
    "underwear",
    "activewear",
    "set",
]

GenderTarget = Literal["men", "women", "unisex"]

ColorFamily = Literal["neutral", "earth", "pastel", "jewel", "bright", "dark"]
Undertone = Literal["warm", "cool", "neutral"]

Pattern = Literal[
    "solid",
    "stripe",
    "check",
    "plaid",
    "houndstooth",
    "floral",
    "polka",
    "animal",
    "geometric",
    "abstract",
    "graphic",
    "logo",
    "camo",
    "tie-dye",
    "paisley",
]
PatternScale = Literal["small", "medium", "large"]

Texture = Literal["smooth", "ribbed", "textured", "fuzzy", "sheer", "glossy"]
Weight = Literal["light", "mid", "heavy"]

Fit = Literal["skinny", "slim", "regular", "relaxed", "oversized"]
Length = Literal["cropped", "regular", "longline", "mini", "midi", "maxi", "ankle", "full"]

Season = Literal["spring", "summer", "autumn", "winter"]
LayeringRole = Literal["base", "mid", "outer", "standalone"]
StatementLevel = Literal["basic", "accent", "statement"]

TagSource = Literal["model", "user", "catalog", "ingest"]


class GarmentTags(BaseModel):
    """Rich garment tag document stored as JSONB."""

    # Identity
    category: Category | None = None
    subcategory: str | None = None
    gender_target: GenderTarget | None = None
    brand: str | None = None
    name: str | None = None

    # Colour
    primary_color: str | None = None
    secondary_colors: list[str] = Field(default_factory=list)
    color_hex: list[str] = Field(default_factory=list)
    color_family: ColorFamily | None = None
    undertone: Undertone | None = None

    # Pattern
    pattern: Pattern | None = None
    pattern_scale: PatternScale | None = None

    # Material
    materials: list[str] = Field(default_factory=list)
    texture: Texture | None = None
    weight: Weight | None = None

    # Construction
    fit: Fit | None = None
    length: Length | None = None
    rise: str | None = None
    neckline: str | None = None
    collar: str | None = None
    lapel: str | None = None
    sleeve_length: str | None = None
    sleeve_style: str | None = None
    closure: str | None = None
    waist: str | None = None
    leg_shape: str | None = None
    heel_height: str | None = None
    toe_shape: str | None = None
    details: list[str] = Field(default_factory=list)

    # Style
    styles: list[str] = Field(default_factory=list)
    formality: int | None = Field(default=None, ge=1, le=5)
    occasions: list[str] = Field(default_factory=list)

    # Season
    seasons: list[Season] = Field(default_factory=list)
    warmth: int | None = Field(default=None, ge=1, le=5)
    rain_suitable: bool | None = None
    layering_role: LayeringRole | None = None

    # Pairing hints
    pairs_well_with: list[str] = Field(default_factory=list)
    statement_level: StatementLevel | None = None

    # Meta
    tag_version: int = 1
    confidence: dict[str, float] = Field(default_factory=dict)
    source: dict[str, TagSource] = Field(default_factory=dict)

    model_config = {"extra": "ignore"}

    def merge_user_edits(self, patch: dict[str, Any]) -> "GarmentTags":
        """Apply user edits; mark patched fields as source=user (never overwritten by model)."""
        data = self.model_dump()
        for key, value in patch.items():
            if key in {"confidence", "source", "tag_version"}:
                continue
            if value is None:
                continue
            data[key] = value
            sources = dict(data.get("source") or {})
            sources[key] = "user"
            data["source"] = sources
        return GarmentTags.model_validate(data)

    def apply_model_tags(self, model_tags: "GarmentTags" | dict[str, Any]) -> "GarmentTags":
        """Merge model output without overwriting fields marked source=user."""
        incoming = (
            model_tags
            if isinstance(model_tags, GarmentTags)
            else GarmentTags.model_validate(model_tags)
        )
        current = self.model_dump()
        user_locked = {
            k for k, v in (current.get("source") or {}).items() if v == "user"
        }
        new_data = incoming.model_dump()
        for key, value in new_data.items():
            if key in {"confidence", "source", "tag_version"}:
                continue
            if key in user_locked:
                continue
            if value is None or value == [] or value == {}:
                continue
            current[key] = value
            sources = dict(current.get("source") or {})
            sources.setdefault(key, "model")
            current["source"] = sources
        # merge confidence for non-user fields
        conf = dict(current.get("confidence") or {})
        for key, score in (new_data.get("confidence") or {}).items():
            if key not in user_locked:
                conf[key] = score
        current["confidence"] = conf
        current["tag_version"] = max(
            int(current.get("tag_version") or 1),
            int(new_data.get("tag_version") or 1),
        )
        return GarmentTags.model_validate(current)

    def canonical_description(self) -> str:
        """Build embeddable text description from tags."""
        parts: list[str] = []
        if self.primary_color:
            parts.append(self.primary_color)
        if self.materials:
            parts.append("/".join(self.materials[:3]))
        if self.fit:
            parts.append(f"{self.fit} fit")
        name_bits = [self.subcategory or self.category or "garment"]
        if self.name:
            name_bits = [self.name]
        parts.extend(name_bits)
        if self.styles:
            parts.append(", ".join(self.styles[:3]))
        if self.formality is not None:
            parts.append(f"formality {self.formality}")
        if self.seasons:
            parts.append("/".join(self.seasons))
        if self.occasions:
            parts.append("for " + ", ".join(self.occasions[:3]))
        if self.brand:
            parts.append(f"by {self.brand}")
        text = " ".join(str(p) for p in parts if p)
        return text.strip() or "garment"

    @classmethod
    def json_schema_for_llm(cls) -> dict[str, Any]:
        """Loose JSON schema for Azure OpenAI structured output."""
        return {
            "type": "object",
            "properties": {
                "garments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {
                                "type": "string",
                                "enum": [
                                    "top",
                                    "bottom",
                                    "dress",
                                    "outerwear",
                                    "footwear",
                                    "bag",
                                    "accessory",
                                    "jewellery",
                                    "swimwear",
                                    "underwear",
                                    "activewear",
                                    "set",
                                ],
                            },
                            "subcategory": {"type": "string"},
                            "layering_role": {
                                "type": "string",
                                "enum": ["base", "mid", "outer", "standalone"],
                            },
                            "gender_target": {"type": "string"},
                            "brand": {"type": "string"},
                            "name": {"type": "string"},
                            "primary_color": {"type": "string"},
                            "secondary_colors": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "color_hex": {"type": "array", "items": {"type": "string"}},
                            "color_family": {"type": "string"},
                            "undertone": {"type": "string"},
                            "pattern": {"type": "string"},
                            "pattern_scale": {"type": "string"},
                            "materials": {"type": "array", "items": {"type": "string"}},
                            "texture": {"type": "string"},
                            "weight": {"type": "string"},
                            "fit": {"type": "string"},
                            "length": {"type": "string"},
                            "styles": {"type": "array", "items": {"type": "string"}},
                            "formality": {"type": "integer"},
                            "occasions": {"type": "array", "items": {"type": "string"}},
                            "seasons": {"type": "array", "items": {"type": "string"}},
                            "warmth": {"type": "integer"},
                            "rain_suitable": {"type": "boolean"},
                            "pairs_well_with": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "statement_level": {"type": "string"},
                            "details": {"type": "array", "items": {"type": "string"}},
                            "confidence": {"type": "object"},
                        },
                    },
                }
            },
            "required": ["garments"],
        }
