from app.core.errors import BusyError, ConsentRequired, error_body


def test_error_body_includes_retry_after():
    exc = BusyError("tryon_busy", "busy", retry_after=120)
    body = error_body(exc)
    assert body["error"]["code"] == "tryon_busy"
    assert body["error"]["retry_after"] == 120


def test_consent_required_details():
    exc = ConsentRequired("body_photo")
    body = error_body(exc)
    assert body["error"]["purpose"] == "body_photo"
