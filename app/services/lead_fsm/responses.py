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
    ✔ authoritative next_field-driven prompting
    ✔ prevents repeated field prompts
    ✔ deterministic conversational progression
    ✔ retry-safe validation handling
    ✔ stable lead capture flow
    ✔ multi-tenant safe prompting
    ✔ prevents stale lead_data branching
    ✔ requirement collection support
    ✔ confirmation support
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

        raw_next_field = context_data.get(
            "next_field"
        )

        next_field = (
            str(raw_next_field).strip().lower()
            if raw_next_field is not None
            else None
        )
        # -------------------------------------------------
        # SELF-HEALING FSM SAFETY
        # -------------------------------------------------

        if (
                next_field == "name"
                and lead_data.get("name")
        ):
            next_field = "phone"

        if (
                next_field == "phone"
                and lead_data.get("phone")
        ):
            next_field = "confirm"

        if (
                not next_field
                and lead_data.get("name")
                and lead_data.get("phone")
        ):
            return None

        user_name = str(
            lead_data.get(
                "name",
                ""
            )
            or ""
        ).strip()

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

            if user_name:

                return (
                    f"Thanks {user_name}, "
                    f"could you share your phone number "
                    f"so {client_name} can contact you?"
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
        # REQUIREMENT COLLECTION
        # ---------------------------------------------

        if next_field == "requirement":

            return (
                "Could you share your requirement?"
            )

        # ---------------------------------------------
        # CONFIRM COLLECTION
        # ---------------------------------------------

        if next_field == "confirm":

            return (
                "Thanks! Our team will contact you shortly."
            )

        # ---------------------------------------------
        # FINAL SAFE FALLBACK
        # ---------------------------------------------

        if (
                lead_data.get("name")
                and not lead_data.get("phone")
        ):
            return (
                f"Thanks {user_name}, "
                f"could you share your phone number?"
            )

        if (
                lead_data.get("phone")
                and not lead_data.get("name")
        ):
            return (
                "Could you share your name?"
            )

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

        if lead_data.get("requirement"):

            summary_bits.append(
                f"Requirement: {lead_data['requirement']}"
            )

        details = (
            "\n".join(
                f"- {bit}"
                for bit in summary_bits
            )
            or "- Lead details captured"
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
    # CAPTURED STATE
    # -------------------------------------------------

    if fsm_state == LeadFSMState.captured:

        return (
            "Thanks! Our team will contact you shortly."
        )

    # -------------------------------------------------
    # DEFAULT
    # -------------------------------------------------

    return None