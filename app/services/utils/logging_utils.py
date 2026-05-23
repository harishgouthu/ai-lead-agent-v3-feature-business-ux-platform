import re
from typing import Any

import unicodedata
import logging
from app.db.models import LeadFSMState
logger = logging.getLogger(__name__)

def _redact_scalar(
    value: Any,
) -> Any:

    # -------------------------------------------------
    # SAFE PRIMITIVES
    # -------------------------------------------------

    if value is None or isinstance(
        value,
        (
            bool,
            int,
            float,
        ),
    ):
        return value

    # -------------------------------------------------
    # SAFE STRING CONVERSION
    # -------------------------------------------------

    try:
        text = str(value)
    except Exception:
        return "<unserializable>"

    text = unicodedata.normalize(
        "NFKC",
        text,
    )

    text = re.sub(
        r"\s+",
        " ",
        text,
    ).strip()

    if not text:
        return ""

    lowered = text.lower()

    # -------------------------------------------------
    # API KEY / TOKEN REDACTION
    # -------------------------------------------------

    sensitive_patterns = [
        r"sk-[a-zA-Z0-9]{16,}",
        r"AIza[0-9A-Za-z\-_]{20,}",
        r"ghp_[A-Za-z0-9]{20,}",
        r"bearer\s+[A-Za-z0-9\-_\.]+",
        r"token\s*[:=]\s*[A-Za-z0-9\-_\.]+",
        r"password\s*[:=]\s*.+",
        r"secret\s*[:=]\s*.+",
        r"api[_\- ]?key\s*[:=]\s*.+",
    ]

    for pattern in sensitive_patterns:

        if re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        ):
            return "[redacted_secret]"

    # -------------------------------------------------
    # PHONE NUMBER REDACTION
    # -------------------------------------------------

    if re.fullmatch(
        r"\+?\d[\d\s().-]{6,}\d",
        text,
    ):

        digits = re.sub(
            r"\D+",
            "",
            text,
        )

        if len(digits) >= 4:
            return (
                "***"
                + digits[-4:]
            )

        return "***"

    # -------------------------------------------------
    # EMAIL REDACTION
    # -------------------------------------------------

    if re.search(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        text,
    ):
        return "[email]"

    # -------------------------------------------------
    # JWT TOKEN REDACTION
    # -------------------------------------------------

    jwt_pattern = (
        r"eyJ[A-Za-z0-9_\-]+"
        r"\.[A-Za-z0-9_\-]+"
        r"\.[A-Za-z0-9_\-]+"
    )

    if re.search(
        jwt_pattern,
        text,
    ):
        return "[jwt_token]"

    # -------------------------------------------------
    # LONG HEX / HASH REDACTION
    # -------------------------------------------------

    if re.fullmatch(
        r"[a-fA-F0-9]{32,}",
        text,
    ):
        return "[hash]"

    # -------------------------------------------------
    # VERY LONG PAYLOAD TRUNCATION
    # -------------------------------------------------

    if len(text) > 300:

        truncated = (
            text[:297]
            .rstrip()
            + "..."
        )

        return truncated

    # -------------------------------------------------
    # CONTROL CHARACTER CLEANUP
    # -------------------------------------------------

    text = "".join(
        ch
        for ch in text
        if unicodedata.category(ch)[0]
        != "C"
        or ch in "\n\t"
    )

    return text

def _log_extra(
    **values: Any,
) -> dict[str, Any]:

    safe_payload: dict[str, Any] = {}

    for key, value in values.items():

        safe_key = str(key)

        try:

            # -------------------------------------------------
            # REDACTION
            # -------------------------------------------------

            redacted = _redact_scalar(
                value
            )

            # -------------------------------------------------
            # SAFE SERIALIZATION
            # -------------------------------------------------

            if isinstance(
                redacted,
                (
                    str,
                    int,
                    float,
                    bool,
                ),
            ) or redacted is None:

                safe_value = redacted

            elif isinstance(
                redacted,
                (
                    list,
                    tuple,
                    set,
                ),
            ):

                safe_value = [
                    _redact_scalar(v)
                    for v in list(redacted)[
                        :20
                    ]
                ]

            elif isinstance(
                redacted,
                dict,
            ):

                safe_value = {
                    str(k): _redact_scalar(v)
                    for k, v in list(
                        redacted.items()
                    )[:20]
                }

            else:

                safe_value = str(
                    redacted
                )

            # -------------------------------------------------
            # STRING CLEANUP
            # -------------------------------------------------

            if isinstance(
                safe_value,
                str,
            ):

                safe_value = unicodedata.normalize(
                    "NFKC",
                    safe_value,
                )

                safe_value = re.sub(
                    r"\s+",
                    " ",
                    safe_value,
                ).strip()

                # prevent gigantic logs
                if len(safe_value) > 500:

                    safe_value = (
                        safe_value[:497]
                        + "..."
                    )

            safe_payload[
                safe_key
            ] = safe_value

        except Exception as exc:

            safe_payload[
                safe_key
            ] = (
                f"<log_error:"
                f"{type(exc).__name__}>"
            )

    return safe_payload

def _coerce_fsm_state(
    value: Any,
    default: LeadFSMState = LeadFSMState.collecting,
) -> LeadFSMState:

    if isinstance(
        value,
        LeadFSMState,
    ):
        return value

    if value is None:
        return default

    normalized = (
        str(value)
        .strip()
    )

    try:
        return LeadFSMState(
            normalized
        )

    except ValueError:

        try:
            return LeadFSMState(
                normalized.lower()
            )

        except ValueError:

            logger.warning(
                "invalid_fsm_state_detected",
                extra=_log_extra(
                    raw_value=value,
                    normalized=normalized,
                    default=default.value,
                ),
            )

            return default