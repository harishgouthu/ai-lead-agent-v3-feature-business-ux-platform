(venv) PS D:\ai-lead-agent> pytest -q
.............FFF...........................................................                                                                   [100%]
===================================================================== FAILURES =====================================================================
____________________________________________ test_validate_client_api_key_requires_client_id_path_param ____________________________________________

    @pytest.mark.asyncio
    async def test_validate_client_api_key_requires_client_id_path_param():
        client = Client(
            id="tenant-1",
            name="Tenant",
            slug="tenant",
            api_key_hash=hash_api_key("master"),
        )
        db = FakeDBSession(client)
    
        # New enterprise behavior:
        # Missing client_id should not authenticate.
        # It may either:
        # - return None
        # - or raise standardized HTTPException
        try:
            result = await validate_client_api_key(
                db=db,
                client_id=None,
                x_api_key="master",
            )
    
            # If no exception raised → must not authenticate
>           assert result is None
E           assert <app.db.models.Client object at 0x000001716C37C7D0> is None

tests\test_chat_tokens.py:119: AssertionError
_____________________________________________ test_create_client_rejects_duplicate_slug_before_insert ______________________________________________

    @pytest.mark.asyncio
    async def test_create_client_rejects_duplicate_slug_before_insert():
        payload = ClientCreate(
            name="Demo Clinic",
            owner_email="owner@example.com",
            slug="demo-clinic",
        )
    
        db = SimpleNamespace(
            execute=AsyncMock(return_value=_ScalarResult("existing-client-id")),
            add=Mock(),
            commit=AsyncMock(),
            rollback=AsyncMock(),
            refresh=AsyncMock(),
            flush=AsyncMock(),
        )
    
        user = SimpleNamespace(role=RoleEnum.admin)
    
        with pytest.raises(HTTPException) as exc:
            await create_client(payload=payload, db=db, user=user)
    
        assert exc.value.status_code == 409
>       assert "conflict" in exc.value.detail.lower()
E       AssertionError: assert 'conflict' in 'client slug already exists.'
E        +  where 'client slug already exists.' = <built-in method lower of str object at 0x000001716BCF5430>()
E        +    where <built-in method lower of str object at 0x000001716BCF5430> = 'Client slug already exists.'.lower
E        +      where 'Client slug already exists.' = HTTPException(status_code=409, detail='Client slug already exists.').detail
E        +        where HTTPException(status_code=409, detail='Client slug already exists.') = <ExceptionInfo HTTPException(status_code=409, detail='Client slug already exists.') tblen=2>.value                                                                                                         

tests\test_clients.py:74: AssertionError
__________________________________________ test_create_client_rolls_back_when_duplicate_slug_race_happens __________________________________________

    @pytest.mark.asyncio
    async def test_create_client_rolls_back_when_duplicate_slug_race_happens():
        payload = ClientCreate(
            name="Demo Clinic",
            owner_email="owner@example.com",
            slug="demo-clinic",
        )
    
        db = SimpleNamespace(
            execute=AsyncMock(return_value=_ScalarResult(None)),
            add=Mock(),
            commit=AsyncMock(
                side_effect=IntegrityError("insert", {}, Exception("duplicate slug"))
            ),
            rollback=AsyncMock(),
            refresh=AsyncMock(),
            flush=AsyncMock(),
        )
    
        user = SimpleNamespace(role=RoleEnum.admin)
    
        with pytest.raises(HTTPException) as exc:
            await create_client(payload=payload, db=db, user=user)
    
        assert exc.value.status_code == 409
>       assert exc.value.detail == "Client slug already exists."
E       AssertionError: assert 'Client slug ...ail conflict.' == 'Client slug already exists.'
E         
E         - Client slug already exists.
E         + Client slug or owner email conflict.

tests\test_clients.py:104: AssertionError
================================================================= warnings summary =================================================================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
============================================================= short test summary info ==============================================================
FAILED tests/test_chat_tokens.py::test_validate_client_api_key_requires_client_id_path_param - assert <app.db.models.Client object at 0x000001716C37C7D0> is None
FAILED tests/test_clients.py::test_create_client_rejects_duplicate_slug_before_insert - AssertionError: assert 'conflict' in 'client slug already exists.'
FAILED tests/test_clients.py::test_create_client_rolls_back_when_duplicate_slug_race_happens - AssertionError: assert 'Client slug ...ail conflict.' == 'Client slug already exists.'
3 failed, 72 passed, 3 warnings in 11.09s