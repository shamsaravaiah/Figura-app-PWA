from uuid import uuid4

from app.core.types import GarmentRef, GarmentSource


def test_garment_ref_roundtrip():
    gid = uuid4()
    ref = GarmentRef(source=GarmentSource.CLOSET, id=gid)
    assert ref.key() == f"closet:{gid}"
    parsed = GarmentRef.parse(ref.key())
    assert parsed.source == GarmentSource.CLOSET
    assert parsed.id == gid
