(venv) PS D:\ai-lead-agent> pytest                 
=============================================================== test session starts ================================================================
platform win32 -- Python 3.11.9, pytest-9.0.2, pluggy-1.6.0
rootdir: D:\ai-lead-agent
configfile: pytest.ini
plugins: anyio-4.12.1, asyncio-1.3.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collected 58 items                                                                                                                                  

tests\test_api_surface.py .                                                                                                                   [  1%]
tests\test_auth.py ....                                                                                                                       [  8%]
tests\test_auth_logout.py F..                                                                                                                 [ 13%]
tests\test_chat.py .                                                                                                                          [ 15%]
tests\test_chat_tokens.py ..                                                                                                                  [ 18%]
tests\test_clients.py ........                                                                                                                [ 32%]
tests\test_clients_extended.py ...                                                                                                            [ 37%]
tests\test_documents_chunks.py FF                                                                                                             [ 41%]
tests\test_hardening.py ..                                                                                                                    [ 44%]
tests\test_lead_fsm.py .                                                                                                                      [ 46%]
tests\test_llm.py ...                                                                                                                         [ 51%]
tests\test_main_middleware.py ..                                                                                                              [ 55%]
tests\test_observability_endpoints.py ....                                                                                                    [ 62%]
tests\test_orchestrator.py .......                                                                                                            [ 74%]
tests\test_rag.py .                                                                                                                           [ 75%]
tests\test_register_flow.py ..........                                                                                                        [ 93%]
tests\test_sessions_endpoints.py ..F                                                                                                          [ 98%]
tests\test_tenant_isolation.py .                                                                                                              [100%]

===================================================================== FAILURES =====================================================================
____________________________________________________ test_logout_revokes_matching_refresh_token ____________________________________________________

jwt = b'abc'

    def _load(jwt):
        if isinstance(jwt, str):
            jwt = jwt.encode("utf-8")
        try:
>           signing_input, crypto_segment = jwt.rsplit(b".", 1)
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E           ValueError: not enough values to unpack (expected 2, got 1)

venv\Lib\site-packages\jose\jws.py:180: ValueError

During handling of the above exception, another exception occurred:

token = 'abc', key = 'a4b787d007ff407991e46aadb97e3c4261b60b96d55f132a182273790c5ec85b', algorithms = ['HS256'], options = {'verify_aud': False}
audience = None, issuer = None, subject = None, access_token = None

    def decode(token, key, algorithms=None, options=None, audience=None, issuer=None, subject=None, access_token=None):
        """Verifies a JWT string's signature and validates reserved claims.
    
        Args:
            token (str): A signed JWS to be verified.
            key (str or iterable): A key to attempt to verify the payload with.
                This can be simple string with an individual key (e.g. "a1234"),
                a tuple or list of keys (e.g. ("a1234...", "b3579"),
                a JSON string, (e.g. '["a1234", "b3579"]'),
                a dict with the 'keys' key that gives a tuple or list of keys (e.g {'keys': [...]} ) or
                a dict or JSON string for a JWK set as defined by RFC 7517 (e.g.
                    {'keys': [{'kty': 'oct', 'k': 'YTEyMzQ'}, {'kty': 'oct', 'k':'YjM1Nzk'}]} or
                    '{"keys": [{"kty":"oct","k":"YTEyMzQ"},{"kty":"oct","k":"YjM1Nzk"}]}'
                ) in which case the keys must be base64 url safe encoded (with optional padding).
            algorithms (str or list): Valid algorithms that should be used to verify the JWS.
            audience (str): The intended audience of the token.  If the "aud" claim is
                included in the claim set, then the audience must be included and must equal
                the provided claim.
            issuer (str or iterable): Acceptable value(s) for the issuer of the token.
                If the "iss" claim is included in the claim set, then the issuer must be
                given and the claim in the token must be among the acceptable values.
            subject (str): The subject of the token.  If the "sub" claim is
                included in the claim set, then the subject must be included and must equal
                the provided claim.
            access_token (str): An access token string. If the "at_hash" claim is included in the
                claim set, then the access_token must be included, and it must match
                the "at_hash" claim.
            options (dict): A dictionary of options for skipping validation steps.
    
                defaults = {
                    'verify_signature': True,
                    'verify_aud': True,
                    'verify_iat': True,
                    'verify_exp': True,
                    'verify_nbf': True,
                    'verify_iss': True,
                    'verify_sub': True,
                    'verify_jti': True,
                    'verify_at_hash': True,
                    'require_aud': False,
                    'require_iat': False,
                    'require_exp': False,
                    'require_nbf': False,
                    'require_iss': False,
                    'require_sub': False,
                    'require_jti': False,
                    'require_at_hash': False,
                    'leeway': 0,
                }
    
        Returns:
            dict: The dict representation of the claims set, assuming the signature is valid
                and all requested data validation passes.
    
        Raises:
            JWTError: If the signature is invalid in any way.
            ExpiredSignatureError: If the signature has expired.
            JWTClaimsError: If any claim is invalid in any way.
    
        Examples:
    
            >>> payload = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhIjoiYiJ9.jiMyrsmD8AoHWeQgmxZ5yq8z0lXS67_QGs52AzC8Ru8'
            >>> jwt.decode(payload, 'secret', algorithms='HS256')
    
        """
    
        defaults = {
            "verify_signature": True,
            "verify_aud": True,
            "verify_iat": True,
            "verify_exp": True,
            "verify_nbf": True,
            "verify_iss": True,
            "verify_sub": True,
            "verify_jti": True,
            "verify_at_hash": True,
            "require_aud": False,
            "require_iat": False,
            "require_exp": False,
            "require_nbf": False,
            "require_iss": False,
            "require_sub": False,
            "require_jti": False,
            "require_at_hash": False,
            "leeway": 0,
        }
    
        if options:
            defaults.update(options)
    
        verify_signature = defaults.get("verify_signature", True)
    
        try:
>           payload = jws.verify(token, key, algorithms, verify=verify_signature)
                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

venv\Lib\site-packages\jose\jwt.py:159: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 
venv\Lib\site-packages\jose\jws.py:74: in verify
    header, payload, signing_input, signature = _load(token)
                                                ^^^^^^^^^^^^
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

jwt = b'abc'

    def _load(jwt):
        if isinstance(jwt, str):
            jwt = jwt.encode("utf-8")
        try:
            signing_input, crypto_segment = jwt.rsplit(b".", 1)
            header_segment, claims_segment = signing_input.split(b".", 1)
            header_data = base64url_decode(header_segment)
        except ValueError:
>           raise JWSError("Not enough segments")
E           jose.exceptions.JWSError: Not enough segments

venv\Lib\site-packages\jose\jws.py:184: JWSError

During handling of the above exception, another exception occurred:

token = 'abc'

    def decode_token(token: str) -> dict[str, Any]:
        """Decode and validate JWT token."""
        settings = get_settings()
        try:
>           return jwt.decode(
                token,
                settings.secret_key,
                algorithms=[settings.algorithm],
                options={"verify_aud": False},
            )

app\core\security.py:125: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

token = 'abc', key = 'a4b787d007ff407991e46aadb97e3c4261b60b96d55f132a182273790c5ec85b', algorithms = ['HS256'], options = {'verify_aud': False}
audience = None, issuer = None, subject = None, access_token = None

    def decode(token, key, algorithms=None, options=None, audience=None, issuer=None, subject=None, access_token=None):
        """Verifies a JWT string's signature and validates reserved claims.
    
        Args:
            token (str): A signed JWS to be verified.
            key (str or iterable): A key to attempt to verify the payload with.
                This can be simple string with an individual key (e.g. "a1234"),
                a tuple or list of keys (e.g. ("a1234...", "b3579"),
                a JSON string, (e.g. '["a1234", "b3579"]'),
                a dict with the 'keys' key that gives a tuple or list of keys (e.g {'keys': [...]} ) or
                a dict or JSON string for a JWK set as defined by RFC 7517 (e.g.
                    {'keys': [{'kty': 'oct', 'k': 'YTEyMzQ'}, {'kty': 'oct', 'k':'YjM1Nzk'}]} or
                    '{"keys": [{"kty":"oct","k":"YTEyMzQ"},{"kty":"oct","k":"YjM1Nzk"}]}'
                ) in which case the keys must be base64 url safe encoded (with optional padding).
            algorithms (str or list): Valid algorithms that should be used to verify the JWS.
            audience (str): The intended audience of the token.  If the "aud" claim is
                included in the claim set, then the audience must be included and must equal
                the provided claim.
            issuer (str or iterable): Acceptable value(s) for the issuer of the token.
                If the "iss" claim is included in the claim set, then the issuer must be
                given and the claim in the token must be among the acceptable values.
            subject (str): The subject of the token.  If the "sub" claim is
                included in the claim set, then the subject must be included and must equal
                the provided claim.
            access_token (str): An access token string. If the "at_hash" claim is included in the
                claim set, then the access_token must be included, and it must match
                the "at_hash" claim.
            options (dict): A dictionary of options for skipping validation steps.
    
                defaults = {
                    'verify_signature': True,
                    'verify_aud': True,
                    'verify_iat': True,
                    'verify_exp': True,
                    'verify_nbf': True,
                    'verify_iss': True,
                    'verify_sub': True,
                    'verify_jti': True,
                    'verify_at_hash': True,
                    'require_aud': False,
                    'require_iat': False,
                    'require_exp': False,
                    'require_nbf': False,
                    'require_iss': False,
                    'require_sub': False,
                    'require_jti': False,
                    'require_at_hash': False,
                    'leeway': 0,
                }
    
        Returns:
            dict: The dict representation of the claims set, assuming the signature is valid
                and all requested data validation passes.
    
        Raises:
            JWTError: If the signature is invalid in any way.
            ExpiredSignatureError: If the signature has expired.
            JWTClaimsError: If any claim is invalid in any way.
    
        Examples:
    
            >>> payload = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhIjoiYiJ9.jiMyrsmD8AoHWeQgmxZ5yq8z0lXS67_QGs52AzC8Ru8'
            >>> jwt.decode(payload, 'secret', algorithms='HS256')
    
        """
    
        defaults = {
            "verify_signature": True,
            "verify_aud": True,
            "verify_iat": True,
            "verify_exp": True,
            "verify_nbf": True,
            "verify_iss": True,
            "verify_sub": True,
            "verify_jti": True,
            "verify_at_hash": True,
            "require_aud": False,
            "require_iat": False,
            "require_exp": False,
            "require_nbf": False,
            "require_iss": False,
            "require_sub": False,
            "require_jti": False,
            "require_at_hash": False,
            "leeway": 0,
        }
    
        if options:
            defaults.update(options)
    
        verify_signature = defaults.get("verify_signature", True)
    
        try:
            payload = jws.verify(token, key, algorithms, verify=verify_signature)
        except JWSError as e:
>           raise JWTError(e)
E           jose.exceptions.JWTError: Not enough segments

venv\Lib\site-packages\jose\jwt.py:161: JWTError

The above exception was the direct cause of the following exception:

payload = RefreshTokenRequest(refresh_token='abc'), db = namespace(execute=<AsyncMock id='2762598730192'>, commit=<AsyncMock id='2762618465360'>)
current_user = Depends(dependency=<function get_current_user at 0x000002837DCF74C0>, use_cache=True, scope=None)

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    async def logout(
        payload: RefreshTokenRequest,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> Response:
        try:
    
>           token_payload = decode_token(payload.refresh_token)
                            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

app\routers\auth.py:239: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

token = 'abc'

    def decode_token(token: str) -> dict[str, Any]:
        """Decode and validate JWT token."""
        settings = get_settings()
        try:
            return jwt.decode(
                token,
                settings.secret_key,
                algorithms=[settings.algorithm],
                options={"verify_aud": False},
            )
        except JWTError as exc:
>           raise ValueError("Invalid token") from exc
E           ValueError: Invalid token

app\core\security.py:132: ValueError

During handling of the above exception, another exception occurred:

monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x0000028338E3D450>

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

payload = RefreshTokenRequest(refresh_token='abc'), db = namespace(execute=<AsyncMock id='2762598730192'>, commit=<AsyncMock id='2762618465360'>)
current_user = Depends(dependency=<function get_current_user at 0x000002837DCF74C0>, use_cache=True, scope=None)

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    async def logout(
        payload: RefreshTokenRequest,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> Response:
        try:
    
            token_payload = decode_token(payload.refresh_token)
        except ValueError:
>           raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")
E           fastapi.exceptions.HTTPException: 401: Refresh token invalid or revoked.

app\routers\auth.py:241: HTTPException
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
_____________________________________________________ test_list_intent_decisions_returns_rows ______________________________________________________

    @pytest.mark.asyncio
    async def test_list_intent_decisions_returns_rows():
        session = SimpleNamespace(id="s1", client_id="tenant-1")
        rows = [
            SimpleNamespace(
                id=1,
                session_id="s1",
                message_id=1,
                client_id="tenant-1",
                raw_message="hi",
                intent="INFO",
                confidence=0.9,
                runner_up="LEAD",
                runner_up_score=0.1,
                fsm_state_before="IDLE",
                fsm_state_after="IDLE",
                classifier_ms=10,
                created_at=datetime.now(),
            )
        ]
        db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=session), _Result(scalar=1), _Result(rows=rows)]))
        user = SimpleNamespace(role=RoleEnum.admin, client_id=None)
    
>       out = await list_session_intent_decisions("s1", skip=0, limit=50, db=db, user=user)
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

tests\test_sessions_endpoints.py:87: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

session_id = 's1', skip = 0, limit = 50, db = namespace(execute=<AsyncMock id='2762622664208'>)
user = namespace(role=<RoleEnum.admin: 'admin'>, client_id=None)

    @router.get("/{session_id}/intent-decisions", response_model=IntentDecisionLogListResponse)
    async def list_session_intent_decisions(
        session_id: str,
        skip: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=200),
        db: AsyncSession = Depends(get_db),
        user: User = Depends(require_owner_or_admin),
    ) -> IntentDecisionLogListResponse:
    
        session = (
            await db.execute(select(ChatSession).where(ChatSession.id == session_id))
        ).scalar_one_or_none()
    
    
        session = (
            await db.execute(select(ChatSession).where(ChatSession.id == session_id))
        ).scalar_one_or_none()
    
        session = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    
    
        if session is None:
>           raise HTTPException(status_code=404, detail="Session not found")
E           fastapi.exceptions.HTTPException: 404: Session not found

app\routers\sessions.py:219: HTTPException
================================================================= warnings summary =================================================================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

tests/test_api_surface.py::test_openapi_contains_production_routes
  D:\ai-lead-agent\venv\Lib\site-packages\fastapi\openapi\utils.py:255: UserWarning: Duplicate Operation ID list_document_chunks_api_v1_documents__document_id__chunks_get for function list_document_chunks at D:\ai-lead-agent\app\routers\documents.py
    warnings.warn(message, stacklevel=1)

tests/test_api_surface.py::test_openapi_contains_production_routes
  D:\ai-lead-agent\venv\Lib\site-packages\fastapi\openapi\utils.py:255: UserWarning: Duplicate Operation ID list_session_messages_api_v1_sessions__session_id__messages_get for function list_session_messages at D:\ai-lead-agent\app\routers\sessions.py
    warnings.warn(message, stacklevel=1)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
============================================================= short test summary info ==============================================================
FAILED tests/test_auth_logout.py::test_logout_revokes_matching_refresh_token - fastapi.exceptions.HTTPException: 401: Refresh token invalid or revoked.
FAILED tests/test_documents_chunks.py::test_list_document_chunks_returns_paginated_chunks - TypeError: list_document_chunks() got an unexpected keyword argument 'client'
FAILED tests/test_documents_chunks.py::test_list_document_chunks_returns_404_for_missing_document - TypeError: list_document_chunks() got an unexpected keyword argument 'client'
FAILED tests/test_sessions_endpoints.py::test_list_intent_decisions_returns_rows - fastapi.exceptions.HTTPException: 404: Session not found
===================================================== 4 failed, 54 passed, 5 warnings in 7.31s =====================================================
(venv) PS D:\ai-lead-agent> 