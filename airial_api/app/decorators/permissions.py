"""Explicit SpiceDB authorization decorators paired to request structure."""

from functools import wraps

from flask import abort, request
from pydantic import ValidationError

from database.object_models.base import (
    BatchRequest,
    BulkRequest,
    DBbase,
    RequestBase,
)

from .common import authorize_targets


def path_permission_required(
    model_cls: type[DBbase],
    param: str,
    permission: str,
):
    """Authorize a single resource identified by a route path parameter."""

    def wrapper(f):
        @wraps(f)
        def decorated_view(*args, **kwargs):
            raw_id = kwargs.get(param)
            if raw_id is None:
                abort(400, f"Missing path parameter: {param}")

            try:
                parsed = BulkRequest(object_ids=raw_id).object_ids
            except ValidationError:
                abort(400, f"Invalid {param}: {raw_id}")

            if not parsed:
                abort(400, f"Missing path parameter: {param}")

            authorize_targets([(model_cls, parsed[0])], permission=permission)
            return f(*args, **kwargs)

        return decorated_view

    return wrapper


def query_permission_required(permission: str):
    """Authorize resources declared by a validated query model (`IdQuery`)."""

    def wrapper(f):
        @wraps(f)
        def decorated_view(*args, **kwargs):
            query = kwargs.get("query") or getattr(request, "query_params", None)
            if not isinstance(query, RequestBase):
                abort(500, "Missing or invalid RequestBase query model for authorization.")
            authorize_targets(query.auth_targets(), permission=permission)

            return f(*args, **kwargs)

        return decorated_view

    return wrapper


def body_permission_required(permission: str):
    """Authorize resources declared by a validated body model (`ResourceRequest`)."""

    def wrapper(f):
        @wraps(f)
        def decorated_view(*args, **kwargs):
            body = kwargs.get("body") or getattr(request, "body_params", None)
            if not isinstance(body, RequestBase):
                abort(500, "Missing or invalid RequestBase body model for authorization.")
            authorize_targets(body.auth_targets(), permission=permission)

            return f(*args, **kwargs)

        return decorated_view

    return wrapper


def bulk_permission_required(
    permission: str,
    model_cls: type[DBbase] | None = None,
    allow_missing: bool = False,
):
    """Authorize `BulkRequest` (`object_ids`) or `BatchRequest` (`requests`) payloads."""

    def wrapper(f):
        @wraps(f)
        def decorated_view(*args, **kwargs):
            req = (
                kwargs.get("body")
                or kwargs.get("query")
                or getattr(request, "body_params", None)
                or getattr(request, "query_params", None)
            )
            if isinstance(req, BulkRequest):
                if model_cls is None or model_cls.__spice_type__ is None:
                    abort(
                        500,
                        "Missing SpiceDB model class for BulkRequest authorization.",
                    )
                authorize_targets(
                    [(model_cls, req.object_ids)],
                    permission=permission,
                    allow_missing=allow_missing,
                )
            elif isinstance(req, BatchRequest):
                authorize_targets(
                    req.auth_targets(),
                    permission=permission,
                    allow_missing=allow_missing,
                )
            else:
                abort(
                    500,
                    "Missing or invalid BulkRequest/BatchRequest model for authorization.",
                )

            return f(*args, **kwargs)

        return decorated_view

    return wrapper
