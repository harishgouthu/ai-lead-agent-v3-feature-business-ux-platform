from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_MIN_SCORE = Decimal("0")
_MAX_SCORE = Decimal("10")


class GradeValidationError(ValueError):
    """Raised when score or grade inputs are invalid."""



def _to_decimal(value: Decimal | int | float | str, *, field_name: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise GradeValidationError(f"{field_name} must be a valid number") from exc

    if not parsed.is_finite():
        raise GradeValidationError(f"{field_name} must be finite")
    return parsed



def validate_score(value: Decimal | int | float | str, *, field_name: str = "score") -> Decimal:
    score = _to_decimal(value, field_name=field_name)
    if score < _MIN_SCORE or score > _MAX_SCORE:
        raise GradeValidationError(f"{field_name} must be between 0 and 10")
    return score


@dataclass(frozen=True, slots=True)
class GradeComponent:
    name: str
    score: Decimal | int | float | str
    weight: Decimal | int | float | str = 1



def weighted_grade(components: list[GradeComponent]) -> Decimal:
    if not components:
        raise GradeValidationError("at least one grade component is required")

    weighted_sum = Decimal("0")
    total_weight = Decimal("0")

    for component in components:
        score = validate_score(component.score, field_name=f"{component.name}.score")
        weight = _to_decimal(component.weight, field_name=f"{component.name}.weight")
        if weight <= 0:
            raise GradeValidationError(f"{component.name}.weight must be greater than 0")

        weighted_sum += score * weight
        total_weight += weight

    if total_weight <= 0:
        raise GradeValidationError("total_weight must be greater than 0")

    final_score = weighted_sum / total_weight
    return validate_score(
        final_score.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        field_name="final_score",
    )
