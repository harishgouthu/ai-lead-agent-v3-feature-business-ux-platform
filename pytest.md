(venv) PS D:\ai-lead-agent> pytest -q                        
.....................................................................                                                                         [100%]
================================================================= warnings summary =================================================================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
69 passed, 3 warnings in 12.50s
D:\ai-lead-agent\venv\Lib\site-packages\_pytest\unraisableexception.py:33: RuntimeWarning: coroutine 'Connection._cancel' was never awaited
  gc.collect()
RuntimeWarning: Enable tracemalloc to get the object allocation traceback
(venv) PS D:\ai-lead-agent> 
