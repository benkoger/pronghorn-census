# SpiceDB Testing Strategy & Mocking

## Philosophy: No Testing of SpiceDB Itself

In the Airial API test suite, **we have no interest in testing SpiceDB itself**. 
SpiceDB is an external service developed and maintained by Authzed. Validating the gRPC server implementation, datastore consistency levels, or Authzed's graph algorithms within Airial's test runner adds external dependencies and slows down pipeline execution without providing useful verification of Airial application code.

The purpose of API integration testing in Airial is to verify:
1. Flask route handling, payload deserialization, and serialization schemas.
2. Route protection decorators (`@login_required`, `@roles_required`, `@permission_required`).
3. Database queries, transactions, and PostGIS geospatial processing.

---

## MockSpiceClient Mechanics

Testing uses an in-memory client (`airial_api/testing/mock_spicedb.py`) that implements the Authzed client interface (`CheckPermission`, `BulkCheckPermission`, `WriteRelationships`, `LookupResources`).

### Default Permissive Behavior
By default, `MockSpiceClient` evaluates all permission checks (`CheckPermission` and `BulkCheckPermission`) as `CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION`. 

This ensures standard route tests execute with valid access without needing to maintain live gRPC container connections or replicate SpiceDB relationship tables in test runners.

### Inducing Failures for Negative Testing
When a test specifically verifies permission denial or authorization failure (e.g. testing that `401 Unauthorized` or `AuthorizationFailure` is raised when a user lacks access), it can induce denial using the `denied()` context manager:

```python
from app.extensions import base

def test_unauthorized_access(auth_client):
    with base._spice_client.denied():
        response = auth_client.get("/api/v1/projects/58bb015b-cc74-45a2-b986-def9173cdf86")
        assert response.status_code == 401
```

Or for targeted resources:
```python
with base._spice_client.denied_for(resource_ids=["target-uuid"]):
    response = auth_client.get(f"/api/v1/projects/{target_uuid}")
    assert response.status_code == 401
```

The test harness autouse fixture `isolate_spice_mock` in `conftest.py` automatically resets the client back to permissive mode (`allow_all()`) before and after each test, guaranteeing zero test state pollution across tests and parallel worker nodes.

---

## Future Evolution

As the Airial platform matures, if complex fine-grained relationship evaluations (such as transitive permissions across multi-tenant cross-organizational delegations) require live engine verification, native SpiceDB container integration can be introduced in dedicated database-abstraction unit tests.
