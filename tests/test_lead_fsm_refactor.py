from app.services.lead_fsm.collection import LeadCollectionCoordinator
from app.services.lead_fsm.confirmation import LeadConfirmationEngine
from app.services.lead_fsm.context import LeadFSMContext
from app.services.lead_fsm.flow_decision import LeadFlowDecisionEngine


def test_flow_decision_greeting_safety():
    engine = LeadFlowDecisionEngine()
    assert engine.is_pure_greeting_only("hi")
    assert not engine.is_pure_greeting_only("hi my number is 9912897433")


def test_context_round_trip_and_reset():
    ctx = LeadFSMContext.from_dict({"lead_data": {"name": "A"}, "retry_count": 2, "x": 1})
    assert ctx.lead_data["name"] == "A"
    assert ctx.metadata["x"] == 1
    ctx.reset("name")
    assert ctx.next_field == "name"
    assert ctx.retry_count == 0


def test_collection_and_confirmation_engines():
    collection = LeadCollectionCoordinator()
    data = collection.merge_extracted_entities({}, type("X", (), {"name": "Sam", "phone": "123", "requirements": None})())
    step = collection.resolve_collection_step(data, ["name", "phone"])
    assert step["is_complete"] is True
    confirm = LeadConfirmationEngine()
    assert confirm.determine_confirmation_result("yes") == "confirmed"
