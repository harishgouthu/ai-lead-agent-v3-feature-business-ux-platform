import app.services.notification as notification


if not hasattr(notification, "notify_new_lead"):
    async def _notify_new_lead(client_id: str, lead_data: dict[str, str]) -> None:
        _ = (client_id, lead_data)

    notification.notify_new_lead = _notify_new_lead

from app.agents.lead_fsm import LeadFSM


def test_fsm_flow():
    fsm = LeadFSM()
    state, marker = fsm.transition("hi")
    assert state == "COLLECTING"
    assert marker == "ask_name"

    state, marker = fsm.transition("John")
    assert state == "COLLECTING"
    assert marker == "ask_phone"

    state, marker = fsm.transition("123")
    assert state == "COLLECTING"
    assert marker == "ask_requirement"

    state, marker = fsm.transition("need help")
    assert state == "CAPTURED"
    assert marker == "complete"
