from decimal import Decimal

import pytest

from app.domain.grading import GradeComponent, GradeValidationError, validate_score, weighted_grade
from app.domain.pricing import PricingInput, PricingValidationError, calculate_price


def test_calculate_price_returns_rounded_breakdown() -> None:
    result = calculate_price(
        PricingInput(unit_price="19.995", quantity=3, discount_percent="10", tax_percent="8.5")
    )

    assert result.subtotal == Decimal("59.99")
    assert result.discount_amount == Decimal("6.00")
    assert result.taxable_total == Decimal("53.99")
    assert result.tax_amount == Decimal("4.59")
    assert result.total == Decimal("58.58")


@pytest.mark.parametrize(
    ("payload", "expected_error"),
    [
        (PricingInput(unit_price=-1), "unit_price cannot be negative"),
        (PricingInput(unit_price=100, quantity=-1), "quantity cannot be negative"),
        (PricingInput(unit_price=100, discount_percent=110), "discount_percent cannot exceed 100"),
        (PricingInput(unit_price=100, tax_percent=-1), "tax_percent cannot be negative"),
    ],
)
def test_calculate_price_rejects_invalid_values(payload: PricingInput, expected_error: str) -> None:
    with pytest.raises(PricingValidationError, match=expected_error):
        calculate_price(payload)


def test_validate_score_enforces_boundaries() -> None:
    assert validate_score("0") == Decimal("0")
    assert validate_score("10") == Decimal("10")

    with pytest.raises(GradeValidationError, match="between 0 and 10"):
        validate_score("10.01")


def test_weighted_grade_calculates_consistent_0_to_10_score() -> None:
    result = weighted_grade(
        [
            GradeComponent(name="accuracy", score="8.5", weight=2),
            GradeComponent(name="completeness", score="9", weight=1),
            GradeComponent(name="security", score="10", weight=1),
        ]
    )

    assert result == Decimal("9.00")


def test_weighted_grade_rejects_invalid_state() -> None:
    with pytest.raises(GradeValidationError, match="at least one grade component"):
        weighted_grade([])

    with pytest.raises(GradeValidationError, match="must be greater than 0"):
        weighted_grade([GradeComponent(name="accuracy", score=8, weight=0)])
