from app.routers.webhooks import _is_duplicate_message_id


def test_is_duplicate_message_id_ignores_blank_ids() -> None:
    seen: set[str] = set()
    assert _is_duplicate_message_id("", seen) is False
    assert _is_duplicate_message_id("   ", seen) is False
    assert seen == set()


def test_is_duplicate_message_id_detects_duplicates() -> None:
    seen: set[str] = set()
    assert _is_duplicate_message_id("wamid-1", seen) is False
    assert _is_duplicate_message_id("wamid-1", seen) is True
    assert _is_duplicate_message_id("  wamid-1  ", seen) is True
