from app.agents.lead_fsm import LeadFSM


def test_fsm_flow():
    fsm = LeadFSM()
    state, marker = fsm.transition('hi')
    assert state == 'COLLECTING'
    assert marker == 'ask_name'

    state, marker = fsm.transition('John')
    assert state == 'COLLECTING'
    assert marker == 'ask_phone'

    state, marker = fsm.transition('123')
    assert state == 'COLLECTING'
    assert marker == 'ask_requirement'

    state, marker = fsm.transition('need help')
    assert state == 'CAPTURED'
    assert marker == 'complete'
