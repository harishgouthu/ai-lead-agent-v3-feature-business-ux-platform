Read the entire repository, starting with pytest.md, then inspect all relevant modules.

Act as a senior software architect and production readiness auditor.

Evaluate whether this system is truly production-grade.

Assess across these dimensions:

1) Architecture quality
   - async design correctness
   - separation of concerns
   - lifecycle management
   - dependency handling

2) Security
   - authentication & authorization robustness
   - input validation
   - error handling safety
   - secret/config management
   - CORS & middleware safety

3) Database layer
   - connection pooling
   - transaction handling
   - session lifecycle correctness
   - migration strategy
   - failure handling

4) Observability
   - logging quality
   - request tracing
   - structured logs
   - metrics readiness

5) Scalability & performance
   - concurrency safety
   - blocking calls inside async
   - startup cost (e.g., vector index loading)
   - memory risks

6) Test quality
   - coverage depth
   - edge case handling
   - failure path coverage
   - isolation & async correctness

7) Deployment readiness
   - environment config discipline
   - production vs development separation
   - fault tolerance

Output format:
- Overall production-readiness score (0–10)
- What is strong
- What is risky
- What is missing
- Concrete improvements required to reach enterprise-grade