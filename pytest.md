(venv) PS D:\ai-lead-agent> pytest -q

====================================================================== ERRORS ======================================================================
______________________________________________________ ERROR collecting tests/test_clients.py ______________________________________________________
ImportError while importing test module 'D:\ai-lead-agent\tests\test_clients.py'.
Hint: make sure your test modules/packages have valid Python names.
Traceback:
C:\Users\haris\AppData\Local\Programs\Python\Python311\Lib\importlib\__init__.py:126: in import_module
    return _bootstrap._gcd_import(name[level:], package, level)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
tests\test_clients.py:8: in <module>
    from app.routers.clients import create_client, delete_client, get_client, list_clients, update_client                                            
E   ImportError: cannot import name 'delete_client' from 'app.routers.clients' (D:\ai-lead-agent\app\routers\clients.py)                             
_________________________________________________ ERROR collecting tests/test_clients_extended.py __________________________________________________
ImportError while importing test module 'D:\ai-lead-agent\tests\test_clients_extended.py'.
Hint: make sure your test modules/packages have valid Python names.                                                                                  
Traceback:                                                                                                                                           
C:\Users\haris\AppData\Local\Programs\Python\Python311\Lib\importlib\__init__.py:126: in import_module                                               
    return _bootstrap._gcd_import(name[level:], package, level)                                                                                      
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^                                                                                      
tests\test_clients_extended.py:9: in <module>                                                                                                        
    from app.routers.clients import delete_client, get_client, update_client                                                                         
E   ImportError: cannot import name 'delete_client' from 'app.routers.clients' (D:\ai-lead-agent\app\routers\clients.py)                             
_____________________________________________________ ERROR collecting tests/test_lead_fsm.py ______________________________________________________
ImportError while importing test module 'D:\ai-lead-agent\tests\test_lead_fsm.py'.
Hint: make sure your test modules/packages have valid Python names.                                                                                  
Traceback:                                                                                                                                           
C:\Users\haris\AppData\Local\Programs\Python\Python311\Lib\importlib\__init__.py:126: in import_module                                               
    return _bootstrap._gcd_import(name[level:], package, level)                                                                                      
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^                                                                                      
tests\test_lead_fsm.py:1: in <module>                                                                                                                
    from app.agents.lead_fsm import LeadFSM                                                                                                          
app\agents\lead_fsm.py:11: in <module>                                                                                                               
    from app.services.notification import notify_new_lead                                                                                            
E   ImportError: cannot import name 'notify_new_lead' from 'app.services.notification' (D:\ai-lead-agent\app\services\notification.py)               
___________________________________________________ ERROR collecting tests/test_orchestrator.py ____________________________________________________
ImportError while importing test module 'D:\ai-lead-agent\tests\test_orchestrator.py'.
Hint: make sure your test modules/packages have valid Python names.                                                                                  
Traceback:                                                                                                                                           
C:\Users\haris\AppData\Local\Programs\Python\Python311\Lib\importlib\__init__.py:126: in import_module                                               
    return _bootstrap._gcd_import(name[level:], package, level)                                                                                      
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^                                                                                      
tests\test_orchestrator.py:2: in <module>                                                                                                            
    from app.agents.orchestrator import (                                                                                                            
app\agents\orchestrator.py:10: in <module>                                                                                                           
    from app.agents.lead_fsm import LeadFSM                                                                                                          
app\agents\lead_fsm.py:11: in <module>                                                                                                               
    from app.services.notification import notify_new_lead                                                                                            
E   ImportError: cannot import name 'notify_new_lead' from 'app.services.notification' (D:\ai-lead-agent\app\services\notification.py)               
___________________________________________________ ERROR collecting tests/test_register_flow.py ___________________________________________________
ImportError while importing test module 'D:\ai-lead-agent\tests\test_register_flow.py'.
Hint: make sure your test modules/packages have valid Python names.                                                                                  
Traceback:                                                                                                                                           
C:\Users\haris\AppData\Local\Programs\Python\Python311\Lib\importlib\__init__.py:126: in import_module                                               
    return _bootstrap._gcd_import(name[level:], package, level)                                                                                      
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^                                                                                      
tests\test_register_flow.py:8: in <module>                                                                                                           
    from app.routers.auth import login, logout, logout_all, register                                                                                 
E   ImportError: cannot import name 'register' from 'app.routers.auth' (D:\ai-lead-agent\app\routers\auth.py)                                        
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
ERROR tests/test_clients.py
ERROR tests/test_clients_extended.py
ERROR tests/test_lead_fsm.py
ERROR tests/test_orchestrator.py
ERROR tests/test_register_flow.py
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!! Interrupted: 5 errors during collection !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
4 warnings, 5 errors in 0.58s
(venv) PS D:\ai-lead-agent> 