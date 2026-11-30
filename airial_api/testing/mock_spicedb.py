"""Mock SpiceDB client with failure-induction capabilities for API testing.

Defaults to granting all permissionships so integration tests focus on the API
rather than simulating SpiceDB internals. When a test explicitly verifies
permission-denied or unauthorized behaviors, it can induce denial via context
managers or helper methods on this client.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from authzed.api.v1 import (
    BulkCheckPermissionPair,
    BulkCheckPermissionRequest,
    BulkCheckPermissionResponse,
    BulkCheckPermissionResponseItem,
    CheckPermissionRequest,
    CheckPermissionResponse,
    RelationshipUpdate,
    WriteRelationshipsRequest,
    WriteRelationshipsResponse,
)


class MockSpiceClient:
    """Mock SpiceDB client providing controlled in-memory permission responses.

    By default, all permission checks evaluate to PERMISSIONSHIP_HAS_PERMISSION.
    Tests can induce permission denial globally or selectively for specific
    resources using the `denied()`, `denied_for()`, or `deny_*` helpers.
    """

    def __init__(self) -> None:
        """Initializes the mock client with default permissive state."""
        self._deny_all: bool = False
        self._denied_resources: set[str] = set()
        self._denied_types: set[str] = set()
        self._denied_permissions: set[str] = set()
        self.relationships: set[tuple[str, str, str, str, str]] = set()

    # -------------------------------------------------------------------------
    # Failure Induction Helpers & Context Managers
    # -------------------------------------------------------------------------

    def deny_all(self) -> None:
        """Induces permission denial for all subsequent permission checks."""
        self._deny_all = True

    def allow_all(self) -> None:
        """Restores default behavior where all permission checks succeed."""
        self._deny_all = False
        self._denied_resources.clear()
        self._denied_types.clear()
        self._denied_permissions.clear()

    def reset(self) -> None:
        """Resets the mock client state completely."""
        self.allow_all()
        self.relationships.clear()

    def deny_resource(self, resource_id: str) -> None:
        """Induces denial for any check targeting the specified resource ID."""
        self._denied_resources.add(str(resource_id))

    def allow_resource(self, resource_id: str) -> None:
        """Removes the denial override for the specified resource ID."""
        self._denied_resources.discard(str(resource_id))

    @contextmanager
    def denied(self) -> Generator[None]:
        """Context manager temporarily inducing permission denial for all checks.

        Example:
            with base._spice_client.denied():
                response = client.get("/api/v1/projects")
                assert response.status_code == 401
        """
        prev = self._deny_all
        self._deny_all = True
        try:
            yield
        finally:
            self._deny_all = prev

    @contextmanager
    def denied_for(
        self,
        *,
        resource_ids: list[str] | set[str] | None = None,
        resource_types: list[str] | set[str] | None = None,
        permissions: list[str] | set[str] | None = None,
    ) -> Generator[None]:
        """Context manager temporarily inducing denial for specific targets.

        Args:
            resource_ids: Resource UUID strings to deny.
            resource_types: Resource type names (e.g. 'organization') to deny.
            permissions: Specific permission names (e.g. 'access') to deny.
        """
        added_res = set(map(str, resource_ids or [])) - self._denied_resources
        added_types = set(resource_types or []) - self._denied_types
        added_perms = set(permissions or []) - self._denied_permissions

        self._denied_resources.update(added_res)
        self._denied_types.update(added_types)
        self._denied_permissions.update(added_perms)

        try:
            yield
        finally:
            self._denied_resources.difference_update(added_res)
            self._denied_types.difference_update(added_types)
            self._denied_permissions.difference_update(added_perms)

    # -------------------------------------------------------------------------
    # Evaluation Logic
    # -------------------------------------------------------------------------

    def _is_denied(self, res_type: str, res_id: str, permission: str) -> bool:
        """Determines whether a permission check matches an induced denial."""
        if self._deny_all:
            return True
        if str(res_id) in self._denied_resources:
            return True
        if res_type in self._denied_types:
            return True
        return permission in self._denied_permissions

    # -------------------------------------------------------------------------
    # SpiceDB Client API Implementation
    # -------------------------------------------------------------------------

    def CheckPermission(self, request: CheckPermissionRequest) -> CheckPermissionResponse:
        """Evaluates a single permission check request.

        Args:
            request: CheckPermissionRequest containing subject, resource, and permission.

        Returns:
            CheckPermissionResponse indicating whether permission is granted.
        """
        res_type = request.resource.object_type
        res_id = request.resource.object_id
        permission = request.permission

        if self._is_denied(res_type, res_id, permission):
            return CheckPermissionResponse(
                permissionship=CheckPermissionResponse.PERMISSIONSHIP_NO_PERMISSION
            )
        return CheckPermissionResponse(
            permissionship=CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION
        )

    def BulkCheckPermission(
        self, request: BulkCheckPermissionRequest
    ) -> BulkCheckPermissionResponse:
        """Evaluates bulk permission checks for multiple resource-subject pairs.

        Args:
            request: BulkCheckPermissionRequest containing items to verify.

        Returns:
            BulkCheckPermissionResponse containing granted/denied permissions for each item.
        """
        pairs = []
        for item in request.items:
            res_type = item.resource.object_type
            res_id = item.resource.object_id
            permission = item.permission

            if self._is_denied(res_type, res_id, permission):
                status = CheckPermissionResponse.PERMISSIONSHIP_NO_PERMISSION
            else:
                status = CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION

            pairs.append(
                BulkCheckPermissionPair(
                    request=item,
                    item=BulkCheckPermissionResponseItem(permissionship=status),
                )
            )
        return BulkCheckPermissionResponse(pairs=pairs)

    def WriteRelationships(
        self, request: WriteRelationshipsRequest
    ) -> WriteRelationshipsResponse:
        """Simulates writing relationship updates to SpiceDB.

        Args:
            request: WriteRelationshipsRequest containing relationship updates.

        Returns:
            WriteRelationshipsResponse indicating success.
        """
        for update in request.updates:
            rel = update.relationship
            entry = (
                rel.resource.object_type,
                rel.resource.object_id,
                rel.relation,
                rel.subject.object.object_type,
                rel.subject.object.object_id,
            )
            if update.operation in (
                RelationshipUpdate.Operation.OPERATION_CREATE,
                RelationshipUpdate.Operation.OPERATION_TOUCH,
            ):
                self.relationships.add(entry)
            elif update.operation == RelationshipUpdate.Operation.OPERATION_DELETE:
                self.relationships.discard(entry)

        return WriteRelationshipsResponse()

    def LookupResources(self, request: Any) -> list[str]:
        """Simulates looking up resources accessible by a subject.

        Args:
            request: LookupResourcesRequest.

        Returns:
            list[str]: Resource IDs accessible by the subject.
        """
        res_type = getattr(request, "resource_object_type", "")
        return [
            r_id for (r_type, r_id, _, _, _) in self.relationships if r_type == res_type
        ]
