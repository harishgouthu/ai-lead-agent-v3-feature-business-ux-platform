from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_CURRENCY_PLACES = Decimal("0.01")
_HUNDRED = Decimal("100")


class PricingValidationError(ValueError):
    """Raised when pricing inputs are invalid."""



def _to_decimal(value: Decimal | int | float | str, *, field_name: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise PricingValidationError(f"{field_name} must be a valid number") from exc

    if not parsed.is_finite():
        raise PricingValidationError(f"{field_name} must be finite")
    return parsed



def _validate_non_negative(value: Decimal, *, field_name: str) -> Decimal:
    if value < 0:
        raise PricingValidationError(f"{field_name} cannot be negative")
    return value



def _validate_percentage(value: Decimal, *, field_name: str) -> Decimal:
    _validate_non_negative(value, field_name=field_name)
    if value > 100:
        raise PricingValidationError(f"{field_name} cannot exceed 100")
    return value


@dataclass(frozen=True, slots=True)
class PricingInput:
    unit_price: Decimal | int | float | str
    quantity: Decimal | int | float | str = 1
    discount_percent: Decimal | int | float | str = 0
    tax_percent: Decimal | int | float | str = 0


@dataclass(frozen=True, slots=True)
class PricingBreakdown:
    subtotal: Decimal
    discount_amount: Decimal
    taxable_total: Decimal
    tax_amount: Decimal
    total: Decimal



def calculate_price(data: PricingInput) -> PricingBreakdown:
    unit_price = _validate_non_negative(_to_decimal(data.unit_price, field_name="unit_price"), field_name="unit_price")
    quantity = _validate_non_negative(_to_decimal(data.quantity, field_name="quantity"), field_name="quantity")
    discount_percent = _validate_percentage(
        _to_decimal(data.discount_percent, field_name="discount_percent"),
        field_name="discount_percent",
    )
    tax_percent = _validate_percentage(_to_decimal(data.tax_percent, field_name="tax_percent"), field_name="tax_percent")

    subtotal = unit_price * quantity
    discount_amount = subtotal * (discount_percent / _HUNDRED)
    taxable_total = subtotal - discount_amount
    tax_amount = taxable_total * (tax_percent / _HUNDRED)
    total = taxable_total + tax_amount

    return PricingBreakdown(
        subtotal=subtotal.quantize(_CURRENCY_PLACES, rounding=ROUND_HALF_UP),
        discount_amount=discount_amount.quantize(_CURRENCY_PLACES, rounding=ROUND_HALF_UP),
        taxable_total=taxable_total.quantize(_CURRENCY_PLACES, rounding=ROUND_HALF_UP),
        tax_amount=tax_amount.quantize(_CURRENCY_PLACES, rounding=ROUND_HALF_UP),
        total=total.quantize(_CURRENCY_PLACES, rounding=ROUND_HALF_UP),
    )
