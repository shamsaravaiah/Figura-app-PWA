#!/usr/bin/env python3
"""Seed generic EU size charts used when ingest confidence is low."""

from __future__ import annotations

import asyncio

from app.core.db import SessionLocal
from app.modules.catalog import service as catalog_service

GENERIC = [
    {
        "category_id": "gen-male-blazer",
        "garment_category": "mens-blazer",
        "gender": "male",
        "chart": {
            "size_system": "alpha",
            "measurement_basis": "body",
            "unit_original": "cm",
            "garment_category": "mens-blazer",
            "chart": {
                "S": {"chest_girth_cm": [88, 96], "shoulder_length_cm": [43, 45]},
                "M": {"chest_girth_cm": [96, 104], "shoulder_length_cm": [45, 47]},
                "L": {"chest_girth_cm": [104, 112], "shoulder_length_cm": [47, 49]},
            },
            "confidence": 0.7,
            "warnings": ["generic fallback"],
        },
    },
    {
        "category_id": "gen-female-blazer",
        "garment_category": "womens-blazer",
        "gender": "female",
        "chart": {
            "size_system": "alpha",
            "measurement_basis": "body",
            "unit_original": "cm",
            "garment_category": "womens-blazer",
            "chart": {
                "S": {"chest_girth_cm": [82, 90], "waist_girth_cm": [66, 74]},
                "M": {"chest_girth_cm": [90, 98], "waist_girth_cm": [74, 82]},
                "L": {"chest_girth_cm": [98, 106], "waist_girth_cm": [82, 90]},
            },
            "confidence": 0.7,
            "warnings": ["generic fallback"],
        },
    },
]


async def main() -> None:
    async with SessionLocal() as session:
        for item in GENERIC:
            await catalog_service.upsert_generic_chart(
                session,
                category_id=item["category_id"],
                chart=item["chart"],
                source="generic",
            )
        await session.commit()
    print(f"Seeded {len(GENERIC)} generic charts")


if __name__ == "__main__":
    asyncio.run(main())
