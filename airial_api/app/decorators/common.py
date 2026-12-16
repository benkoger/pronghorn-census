"""Shared authentication guard, UUID resolution, and SpiceDB checks."""

from collections import defaultdict
from typing import Any, cast
from uuid import UUID

from authzed.api.v1 import CheckPermissionResponse, Consistency
from flask import abort
from flask_login import current_user

from app.extensions import base
from database.errors import AuthorizationFailure
from database.object_models.base import (
    AuthTarget,
    BulkRequest,
    DBbase,
    Keyring,
    PrimaryKey,
)
from database.object_models.user_management.users import User

SPICE_BATCH = 500


def _split_target_values(
    value: Any,
) -> tuple[list[PrimaryKey], list[UUID]]:
    """Separate raw target values into deduplicated primary keys and expected Keyring UUIDs."""
    items = value if isinstance(value, list) else [value]
    pks: list[PrimaryKey] = []
    expected_uuids: list[UUID] = []

    for item in items:
        if isinstance(item, (Keyring, tuple)) and len(item) == 2:
            pkey, uuid_val = item[0], item[1]
            pks.append(pkey)
            expected_uuids.append(uuid_val)
        elif item is not None:
            pks.append(item)

    return list(dict.fromkeys(pks)), list(dict.fromkeys(expected_uuids))


def _resolve_model_uuids(
    model_cls: type[DBbase],
    pks: list[PrimaryKey],
    expected_uuids: list[UUID],
    allow_missing: bool,
) -> list[str]:
    """Resolve primary keys to verified UUID strings for a single DBbase model."""
    if not pks:
        return []

    model_name = model_cls.__spice_type__ or model_cls.__name__

    if len(pks) == 1 and isinstance(pks[0], UUID) and not expected_uuids and not allow_missing:
        base._exists(model_cls, pks[0])
        return [str(pks[0])]

    int_ids = [pk for pk in pks if isinstance(pk, int)]
    uuid_ids = [pk for pk in pks if isinstance(pk, UUID)]
    objs = []

    for sub_ids in (int_ids, uuid_ids):
        if not sub_ids:
            continue
        batch = base.bulk_get(model_cls, BulkRequest(object_ids=sub_ids))
        if not allow_missing and len(batch) != len(sub_ids):
            abort(404, f"{model_name} with id of {sub_ids[0]} does not exist!")
        objs.extend(batch)

    found_uuids = {getattr(obj, "uuid", obj) for obj in objs}
    if expected_uuids and any(u not in found_uuids for u in expected_uuids):
        abort(400, f"Mismatched {model_name} id.")

    return list(dict.fromkeys(str(u) for u in found_uuids))


def authorize_targets(
    targets: list[AuthTarget],
    permission: str = "access",
    allow_missing: bool = False,
) -> None:
    """Resolve target identifiers and run one batched SpiceDB permission check."""
    if not targets:
        return

    user = cast(User, current_user)

    grouped_pks: dict[type[DBbase], list[PrimaryKey]] = defaultdict(list)
    grouped_expected: dict[type[DBbase], list[UUID]] = defaultdict(list)

    for model_cls, raw_value in targets:
        if model_cls.__spice_type__ is None:
            abort(500, f"{model_cls.__name__} does not define __spice_type__.")
        if raw_value is None:
            abort(500, f"Received None authorization target for {model_cls.__name__}.")
        pks, expected = _split_target_values(raw_value)
        grouped_pks[model_cls].extend(pks)
        grouped_expected[model_cls].extend(expected)

    check_items = []
    check_targets: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for model_cls, raw_pks in grouped_pks.items():
        spice_type = model_cls.__spice_type__
        if spice_type is None:
            abort(500, f"{model_cls.__name__} does not define __spice_type__.")

        unique_pks = list(dict.fromkeys(raw_pks))
        unique_expected = list(dict.fromkeys(grouped_expected[model_cls]))
        uuids = _resolve_model_uuids(
            model_cls, unique_pks, unique_expected, allow_missing=allow_missing
        )

        for obj_id in uuids:
            pair = (spice_type, obj_id)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            check_items.append(
                base.create_bulk_check_request(
                    object_type=spice_type,
                    object_id=obj_id,
                    subject_id=user.id,
                    permission=permission,
                )
            )
            check_targets.append(pair)

    if not check_items:
        return

    consistency = Consistency(fully_consistent=True)
    for start in range(0, len(check_items), SPICE_BATCH):
        chunk_items = check_items[start : start + SPICE_BATCH]
        chunk_targets = check_targets[start : start + SPICE_BATCH]
        bulk_res = base.bulk_check_permission(chunk_items, consistency=consistency)

        for i, pair in enumerate(bulk_res.pairs):
            if (
                pair.item.permissionship
                != CheckPermissionResponse.PERMISSIONSHIP_HAS_PERMISSION
            ):
                obj_type, obj_id = chunk_targets[i]
                abort(401, str(AuthorizationFailure(user.id, permission, obj_type, obj_id)))
