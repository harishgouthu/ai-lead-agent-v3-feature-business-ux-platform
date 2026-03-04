(venv) PS D:\ai-lead-agent> pytest -q                        
.......FF....F.F...............FFF....F............F........FF.............                                                                   [100%]
===================================================================== FAILURES =====================================================================
____________________________________________________ test_logout_revokes_matching_refresh_token ____________________________________________________

monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x0000029CA98BD590>

    @pytest.mark.asyncio
    async def test_logout_revokes_matching_refresh_token(monkeypatch):
        token_row = SimpleNamespace(revoked=False)
        db = SimpleNamespace(
            execute=AsyncMock(return_value=_Result(token_row)),
            commit=AsyncMock(),
        )
    
>       response = await logout(RefreshTokenRequest(refresh_token="abc"), db=db)
                   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

tests\test_auth_logout.py:27: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

payload = RefreshTokenRequest(refresh_token='abc'), db = namespace(execute=<AsyncMock id='2871883569872'>, commit=<AsyncMock id='2871879166480'>)
current_user = Depends(dependency=<function get_current_user at 0x0000029CEE2BFE20>, use_cache=True, scope=None)

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    async def logout(
        payload: RefreshTokenRequest,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> Response:
        """
        Revoke a single refresh token.
        Requires valid access token — the refresh token must belong to the caller.
        """
        stored = (
            await db.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == _hash_token(payload.refresh_token),
>                   RefreshToken.user_id == current_user.id,  # ownership enforced here
                                            ^^^^^^^^^^^^^^^
                )
            )
        ).scalar_one_or_none()
E       AttributeError: 'Depends' object has no attribute 'id'

app\routers\auth.py:580: AttributeError
________________________________________________ test_logout_returns_unauthorized_for_unknown_token ________________________________________________

    @pytest.mark.asyncio
    async def test_logout_returns_unauthorized_for_unknown_token():
        db = SimpleNamespace(execute=AsyncMock(return_value=_Result(None)), commit=AsyncMock())
    
        with pytest.raises(HTTPException) as exc:
>           await logout(RefreshTokenRequest(refresh_token="abc"), db=db)

tests\test_auth_logout.py:39: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

payload = RefreshTokenRequest(refresh_token='abc'), db = namespace(execute=<AsyncMock id='2871881827728'>, commit=<AsyncMock id='2871884434000'>)
current_user = Depends(dependency=<function get_current_user at 0x0000029CEE2BFE20>, use_cache=True, scope=None)

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    async def logout(
        payload: RefreshTokenRequest,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> Response:
        """
        Revoke a single refresh token.
        Requires valid access token — the refresh token must belong to the caller.
        """
        stored = (
            await db.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == _hash_token(payload.refresh_token),
>                   RefreshToken.user_id == current_user.id,  # ownership enforced here
                                            ^^^^^^^^^^^^^^^
                )
            )
        ).scalar_one_or_none()
E       AttributeError: 'Depends' object has no attribute 'id'

app\routers\auth.py:580: AttributeError
____________________________________________ test_validate_client_api_key_requires_client_id_path_param ____________________________________________

    @pytest.mark.asyncio
    async def test_validate_client_api_key_requires_client_id_path_param():
        client = Client(id="tenant-1", name="Tenant", slug="tenant", api_key_hash=hash_api_key("master"))
        db = FakeDBSession(client)
    
>       with pytest.raises(HTTPException) as exc:
E       Failed: DID NOT RAISE <class 'fastapi.exceptions.HTTPException'>

tests\test_chat_tokens.py:63: Failed
__________________________________________ test_create_client_rolls_back_when_duplicate_slug_race_happens __________________________________________

    @pytest.mark.asyncio
    async def test_create_client_rolls_back_when_duplicate_slug_race_happens():
        payload = ClientCreate(name='Demo Clinic', owner_email='owner@example.com', slug='demo-clinic')
        db = SimpleNamespace(
            execute=AsyncMock(return_value=_ScalarResult(None)),
            add=Mock(),
            commit=AsyncMock(side_effect=IntegrityError('insert', {}, Exception('duplicate slug'))),
            rollback=AsyncMock(),
            refresh=AsyncMock(),
            flush=AsyncMock(),
        )
        user = SimpleNamespace(role=RoleEnum.admin)
    
        with pytest.raises(HTTPException) as exc:
            await create_client(payload=payload, db=db, user=user)
    
        assert exc.value.status_code == 409
>       assert exc.value.detail == 'Client slug already exists.'
E       AssertionError: assert 'Client slug ...ail conflict.' == 'Client slug already exists.'
E         
E         - Client slug already exists.
E         + Client slug or owner email conflict.

tests\test_clients.py:80: AssertionError
________________________________________________ test_list_document_chunks_returns_paginated_chunks ________________________________________________

    @pytest.mark.asyncio
    async def test_list_document_chunks_returns_paginated_chunks():
        chunks = [
            SimpleNamespace(
                id=11,
                document_id=1,
                client_id="tenant-1",
                chunk_index=0,
                content_type=ContentTypeEnum.general,
                section_title=None,
                page_number=1,
                language="en",
                token_count=30,
                created_at=datetime.now(),
                deleted_at=None,
            )
        ]
        db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=1), _Result(scalar=1), _Result(rows=chunks)]))
        client = SimpleNamespace(id="tenant-1")
    
>       out = await list_document_chunks(1, db=db, client=client)
                    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       TypeError: list_document_chunks() got an unexpected keyword argument 'client'

tests\test_documents_chunks.py:50: TypeError
____________________________________________ test_list_document_chunks_returns_404_for_missing_document ____________________________________________

    @pytest.mark.asyncio
    async def test_list_document_chunks_returns_404_for_missing_document():
        db = SimpleNamespace(execute=AsyncMock(return_value=_Result(scalar=None)))
        client = SimpleNamespace(id="tenant-1")
    
        with pytest.raises(HTTPException) as exc:
>           await list_document_chunks(99, db=db, client=client)
                  ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E           TypeError: list_document_chunks() got an unexpected keyword argument 'client'

tests\test_documents_chunks.py:62: TypeError
______________________________________________________ test_document_store_sanitizes_filename ______________________________________________________

    @pytest.mark.asyncio
    async def test_document_store_sanitizes_filename():
        path = await document_store.save("tenant-a", "../../evil.txt", b"x")
>       assert path.name == "evil.txt"
E       AssertionError: assert 'evil_7c1b800a.txt' == 'evil.txt'
E         
E         - evil.txt
E         + evil_7c1b800a.txt

tests\test_hardening.py:10: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
2026-03-04 14:28:05 | INFO     | app.services.document_store | Document saved: client_id=tenant-a filename=evil_7c1b800a.txt size_bytes=1 path=D:\ai-lead-agent\data\documents\tenant-a\evil_7c1b800a.txt
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.services.document_store:document_store.py:213 Document saved: client_id=tenant-a filename=evil_7c1b800a.txt size_bytes=1 path=D:\ai-lead-agent\data\documents\tenant-a\evil_7c1b800a.txt
_______________________________________________ test_generate_response_returns_none_on_empty_choice ________________________________________________

monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x0000029CA9E12090>

    @pytest.mark.asyncio
    async def test_generate_response_returns_none_on_empty_choice(monkeypatch):
        class _Completions:
            async def create(self, **kwargs):
                class _Msg:
                    content = None
    
                class _Choice:
                    message = _Msg()
    
                class _Resp:
                    choices = [_Choice()]
    
                return _Resp()
    
        class _Chat:
            def __init__(self):
                self.completions = _Completions()
    
        class _Client:
            def __init__(self, api_key: str):
                self.chat = _Chat()
    
        monkeypatch.setattr(llm, "get_settings", lambda: _Settings("gsk_test"))
        monkeypatch.setattr(llm, "AsyncGroq", _Client)
    
        result = await llm.generate_response("prompt", fallback_message="fallback")
    
>       assert result is None
E       AssertionError: assert 'Real answer' is None

tests\test_llm.py:83: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
2026-03-04 14:28:05 | INFO     | app.services.llm | LLM call successful: attempt=1 model=llama-3.1-8b-instant prompt_tokens=1 latency_ms=0
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.services.llm:llm.py:197 LLM call successful: attempt=1 model=llama-3.1-8b-instant prompt_tokens=1 latency_ms=0
________________________________________________ test_list_document_chunks_returns_chunks_for_admin ________________________________________________

    @pytest.mark.asyncio
    async def test_list_document_chunks_returns_chunks_for_admin():
        doc = SimpleNamespace(id=10, client_id='c-1', deleted_at=None)
        chunk = SimpleNamespace(
            id=5,
            document_id=10,
            client_id='c-1',
            chunk_index=0,
            content_type='faq',
            section_title=None,
            page_number=None,
            language='en',
            token_count=12,
            created_at='2024-01-01T00:00:00',
            deleted_at=None,
        )
        db = SimpleNamespace(execute=AsyncMock(side_effect=[_ScalarResult(doc), _Rows([chunk]), _Rows([chunk])]))
        user = SimpleNamespace(role=RoleEnum.admin, client_id=None)
    
>       out = await list_document_chunks(document_id=10, skip=0, limit=50, db=db, user=user)
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

tests\test_observability_endpoints.py:85: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 
app\routers\documents.py:600: in list_document_chunks
    client_id = _resolve_client_id(user)
                ^^^^^^^^^^^^^^^^^^^^^^^^
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

user = namespace(role=<RoleEnum.admin: 'admin'>, client_id=None)

    def _resolve_client_id(user: User) -> str:
        """
        Resolve the tenant scope for the current user.
        Admin must be scoped at query level — this is for owner-scoped operations.
        """
        if user.role == RoleEnum.admin:
>           raise HTTPException(
                status_code=400,
                detail="Admin must specify client_id explicitly. Use the admin-scoped endpoint.",
            )
E           fastapi.exceptions.HTTPException: 400: Admin must specify client_id explicitly. Use the admin-scoped endpoint.

app\routers\documents.py:389: HTTPException
__________________________________________________________________ test_chunking ___________________________________________________________________

    def test_chunking():
        chunks = chunk_text('one two three four five', chunk_size=2, overlap=1)
>       assert len(chunks) >= 3
E       assert 0 >= 3
E        +  where 0 = len([])

tests\test_rag.py:6: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
2026-03-04 14:28:10 | WARNING  | app.utils.chunking | chunk_text produced 0 chunks from input of 23 chars — document may be too short or contain only noise.
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
WARNING  app.utils.chunking:chunking.py:178 chunk_text produced 0 chunks from input of 23 chars — document may be too short or contain only noise.
___________________________________________________ test_login_allows_admin_without_client_slug ____________________________________________________

monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x0000029CA9DEAC10>

    @pytest.mark.asyncio
    async def test_login_allows_admin_without_client_slug(monkeypatch):
        db = FakeDBSession()
        admin_user = User(
            id=21,
            email="admin@example.com",
            hashed_password="pw",
            role=RoleEnum.admin,
            client_id=None,
            is_active=True,
        )
        db.queue_execute_result(admin_user)
    
        async def _verify_password_async(plain, hashed):
            return plain == hashed
    
        monkeypatch.setattr(auth, "verify_password_async", _verify_password_async)
    
>       result = await login(
            payload=LoginRequest(email="admin@example.com", password="pw"),
            db=db,
        )

tests\test_register_flow.py:71: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 
app\routers\auth.py:511: in login
    token_pair = await _issue_tokens_for_user(db, user)
                 ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

db = <test_register_flow.FakeDBSession object at 0x0000029CA9DEBD90>, user = <app.db.models.User object at 0x0000029CA9DEA610>

    async def _issue_tokens_for_user(db: AsyncSession, user: User) -> AccessRefreshTokenResponse:
        """Create access + refresh tokens and persist the refresh token hash."""
        access = create_access_token(str(user.id))
        refresh = create_refresh_token(str(user.id))
        payload = decode_token(refresh)
        expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    
>       db.add(
        ^^^^^^
            RefreshToken(
                user_id=user.id,
                token_hash=_hash_token(refresh),
                expires_at=expires_at,
                revoked=False,
            )
        )
E       AttributeError: 'FakeDBSession' object has no attribute 'add'

app\routers\auth.py:433: AttributeError
================================================================= warnings summary =================================================================
app\schemas\chat.py:54
  D:\ai-lead-agent\app\schemas\chat.py:54: UserWarning: `validate_message` overrides an existing Pydantic `@field_validator` decorator
    def validate_message(cls, value: str) -> str:

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
============================================================= short test summary info ==============================================================
FAILED tests/test_auth_logout.py::test_logout_revokes_matching_refresh_token - AttributeError: 'Depends' object has no attribute 'id'
FAILED tests/test_auth_logout.py::test_logout_returns_unauthorized_for_unknown_token - AttributeError: 'Depends' object has no attribute 'id'
FAILED tests/test_chat_tokens.py::test_validate_client_api_key_requires_client_id_path_param - Failed: DID NOT RAISE <class 'fastapi.exceptions.HTTPException'>
FAILED tests/test_clients.py::test_create_client_rolls_back_when_duplicate_slug_race_happens - AssertionError: assert 'Client slug ...ail conflict.' == 'Client slug already exists.'
FAILED tests/test_documents_chunks.py::test_list_document_chunks_returns_paginated_chunks - TypeError: list_document_chunks() got an unexpected keyword argument 'client'
FAILED tests/test_documents_chunks.py::test_list_document_chunks_returns_404_for_missing_document - TypeError: list_document_chunks() got an unexpected keyword argument 'client'
FAILED tests/test_hardening.py::test_document_store_sanitizes_filename - AssertionError: assert 'evil_7c1b800a.txt' == 'evil.txt'
FAILED tests/test_llm.py::test_generate_response_returns_none_on_empty_choice - AssertionError: assert 'Real answer' is None
FAILED tests/test_observability_endpoints.py::test_list_document_chunks_returns_chunks_for_admin - fastapi.exceptions.HTTPException: 400: Admin must specify client_id explicitly. Use the admin-scoped endpoint.
FAILED tests/test_rag.py::test_chunking - assert 0 >= 3
FAILED tests/test_register_flow.py::test_login_allows_admin_without_client_slug - AttributeError: 'FakeDBSession' object has no attribute 'add'
11 failed, 64 passed, 4 warnings in 12.90s
(venv) PS D:\ai-lead-agent> 