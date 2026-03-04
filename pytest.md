(venv) PS D:\ai-lead-agent> pytest -q
.....................................................F.....................................                                                   [100%]
===================================================================== FAILURES =====================================================================
______________________________________ test_list_document_chunks_rejects_admin_without_explicit_tenant_scope _______________________________________

D:\ai-lead-agent\venv\Lib\site-packages\pygments\regexopt.py:78: RuntimeWarning: coroutine 'AsyncMockMixin._execute_mock_call' was never awaited
  for group in groupby(strings, lambda s: s[0] == first[0])) \
RuntimeWarning: Enable tracemalloc to get the object allocation traceback
    @pytest.mark.asyncio
    async def test_list_document_chunks_rejects_admin_without_explicit_tenant_scope():
        db = SimpleNamespace(execute=AsyncMock())
        user = SimpleNamespace(role=RoleEnum.admin, client_id=None)
    
        with pytest.raises(HTTPException) as exc:
>           await list_document_chunks(document_id=10, skip=0, limit=50, db=db, user=user)

tests\test_observability_endpoints.py:72: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 
app\routers\documents.py:209: in list_document_chunks
    _enforce_document_scope(user, doc, scoped_client_id)
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

user = namespace(role=<RoleEnum.admin: 'admin'>, client_id=None), doc = <coroutine object AsyncMockMixin._execute_mock_call at 0x0000022AF9551F40>
scoped_client_id = Query(None)

    def _enforce_document_scope(user: User, doc: Document, scoped_client_id: str | None) -> None:
        if user.role == RoleEnum.admin:
>           if scoped_client_id and doc.client_id != scoped_client_id:
                                    ^^^^^^^^^^^^^
E           AttributeError: 'coroutine' object has no attribute 'client_id'

app\routers\documents.py:88: AttributeError
================================================================= warnings summary =================================================================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

tests/test_observability_endpoints.py::test_list_document_chunks_rejects_admin_without_explicit_tenant_scope
  D:\ai-lead-agent\app\routers\documents.py:206: RuntimeWarning: coroutine 'AsyncMockMixin._execute_mock_call' was never awaited
    scoped_client_id = await _resolve_client_scope(db, user, client_id) if user.role == RoleEnum.admin else None
  Enable tracemalloc to get traceback where the object was allocated.
  See https://docs.pytest.org/en/stable/how-to/capture-warnings.html#resource-warnings for more info.

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
============================================================= short test summary info ==============================================================
FAILED tests/test_observability_endpoints.py::test_list_document_chunks_rejects_admin_without_explicit_tenant_scope - AttributeError: 'coroutine' object has no attribute 'client_id'
1 failed, 90 passed, 4 warnings in 34.47s
(venv) PS D:\ai-lead-agent> 