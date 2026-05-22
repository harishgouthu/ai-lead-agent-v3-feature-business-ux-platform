from typing import Any

from app.db.models import LeadFSMState

from typing import Any

from app.db.models import LeadFSMState


def build_fsm_assistant_response(
    client_name: str,
    fsm_state: LeadFSMState,
    context_data: dict[str, Any],
) -> str | None:
    """
    Production-safe FSM assistant response builder.

    FIXES:
    ✔ prevents repeated field prompts
    ✔ avoids stale next_field issues
    ✔ prioritizes actual captured lead data
    ✔ stable retry handling
    ✔ deterministic conversational flow
    ✔ prevents lead capture loops
    ✔ safe fallback prompting
    ✔ async-safe conversational continuity
    """

    retry_count = int(
        context_data.get(
            "retry_count",
            0,
        )
        or 0
    )

    validation_error = str(
        context_data.get(
            "validation_error"
        )
        or ""
    ).strip().lower()

    # -------------------------------------------------
    # COLLECTING STATE
    # -------------------------------------------------

    if fsm_state == LeadFSMState.collecting:

        lead_data = dict(
            context_data.get(
                "lead_data"
            )
            or {}
        )

        has_name = bool(
            str(
                lead_data.get(
                    "name",
                    ""
                )
            ).strip()
        )

        has_phone = bool(
            str(
                lead_data.get(
                    "phone",
                    ""
                )
            ).strip()
        )

        # -------------------------------------------------
        # PRIORITY:
        # REAL CAPTURED DATA STATE
        # -------------------------------------------------

        if has_name and not has_phone:

            user_name = str(
                lead_data.get(
                    "name",
                    ""
                )
                or ""
            ).strip()

            if (
                validation_error
                == "invalid_phone"
                and retry_count >= 2
            ):
                return (
                    "Please send a valid phone number "
                    "with country code if applicable."
                )

            return (
                f"Thanks {user_name}, "
                f"could you share your phone number "
                f"so {client_name} can contact you?"
            )

        if has_phone and not has_name:

            if (
                validation_error
                == "invalid_name"
                and retry_count >= 2
            ):
                return (
                    "Please share only your name."
                )

            return (
                "Thanks! Could you share your name "
                "so I can complete your request?"
            )

        # -------------------------------------------------
        # FALLBACK TO FSM NEXT FIELD
        # -------------------------------------------------

        next_field = str(
            context_data.get(
                "next_field"
            )
            or "name"
        ).strip().lower()

        # ---------------------------------------------
        # PHONE COLLECTION
        # ---------------------------------------------

        if next_field == "phone":

            if (
                validation_error
                == "invalid_phone"
                and retry_count >= 2
            ):
                return (
                    "Please send a valid phone number "
                    "with country code if applicable."
                )

            return (
                "Could you share your phone number?"
            )

        # ---------------------------------------------
        # NAME COLLECTION
        # ---------------------------------------------

        if next_field == "name":

            if (
                validation_error
                == "invalid_name"
                and retry_count >= 2
            ):
                return (
                    "Please share only your name."
                )

            return (
                "Could you share your name?"
            )

        # ---------------------------------------------
        # FINAL SAFE FALLBACK
        # ---------------------------------------------

        return (
            "Could you share your name "
            "and phone number?"
        )

    # -------------------------------------------------
    # CONFIRMATION STATE
    # -------------------------------------------------

    if fsm_state == LeadFSMState.confirming:

        lead_data = dict(
            context_data.get(
                "lead_data"
            )
            or {}
        )

        summary_bits = []

        if lead_data.get("name"):

            summary_bits.append(
                f"Name: {lead_data['name']}"
            )

        if lead_data.get("phone"):

            summary_bits.append(
                f"Phone: {lead_data['phone']}"
            )

        details = (
            "\n".join(
                f"- {bit}"
                for bit in summary_bits
            )
            or "- Name and phone captured"
        )

        suffix = (
            "\nReply YES to confirm "
            "or NO to update."
        )

        if (
            validation_error
            == "confirm_unclear"
            and retry_count >= 2
        ):
            suffix = (
                "\nPlease reply only YES or NO."
            )

        return (
            f"Please confirm these details:\n"
            f"{details}"
            f"{suffix}"
        )

    # -------------------------------------------------
    # DEFAULT
    # -------------------------------------------------

    return None