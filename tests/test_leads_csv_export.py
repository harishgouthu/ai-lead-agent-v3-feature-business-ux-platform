from datetime import datetime, timezone
from types import SimpleNamespace

from app.routers.leads import _lead_to_csv_row, _safe_csv_cell


def test_safe_csv_cell_prefixes_formula_like_values() -> None:
    assert _safe_csv_cell("=1+1") == "'=1+1"
    assert _safe_csv_cell("+sum(A1:A2)") == "'+sum(A1:A2)"
    assert _safe_csv_cell("-10") == "'-10"
    assert _safe_csv_cell("@cmd") == "'@cmd"


def test_lead_to_csv_row_has_expected_shape_and_sanitizes_cells() -> None:
    lead = SimpleNamespace(
        id=7,
        name="=attacker",
        phone="+1234567890",
        email="test@example.com",
        requirement="@inject",
        source=SimpleNamespace(value="whatsapp"),
        status=SimpleNamespace(value="new"),
        captured_at=datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        notes="-danger",
    )

    row = _lead_to_csv_row(lead)

    assert len(row) == 9
    assert row[0] == 7
    assert row[1] == "'=attacker"
    assert row[2] == "'+1234567890"
    assert row[3] == "test@example.com"
    assert row[4] == "'@inject"
    assert row[5] == "whatsapp"
    assert row[6] == "new"
    assert row[7] == "2025-01-02T03:04:05+00:00"
    assert row[8] == "'-danger"
