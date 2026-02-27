from app.agents.lead_fsm import LeadFSM


def test_fsm_flow():
    fsm = LeadFSM()
    assert fsm.transition('hi')[0] == 'COLLECTING_NAME'
    assert fsm.transition('John')[0] == 'COLLECTING_PHONE'
    assert fsm.transition('123')[0] == 'COLLECTING_REQUIREMENT'
    state, marker = fsm.transition('need help')
    assert state == 'COMPLETE'
    assert marker == 'complete'
