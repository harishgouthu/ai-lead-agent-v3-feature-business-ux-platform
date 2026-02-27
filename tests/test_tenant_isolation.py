from app.db.models import Client, Lead


def test_models_have_client_id():
    assert hasattr(Client, 'id')
    assert hasattr(Lead, 'client_id')
