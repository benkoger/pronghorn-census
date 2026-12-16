"""Database model and request schemas for active measurement units (AmUnit)."""

# ---------------------------------------------------------------------------------------------------------------------------

from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Self
from uuid import UUID

from authzed.api.v1 import RelationshipUpdate
from psycopg import Cursor, sql
from psycopg.rows import class_row
from pydantic import BaseModel, ConfigDict

from database.object_models.base import (
    AuthTarget,
    DBbase,
    Keyring,
    ResourceRequest,
    create_spice_update,
)

# ---------------------------------------------------------------------------------------------------------------------------


class CreateAmUnitReq(ResourceRequest):
    """Request schema for creating an active measurement unit."""

    previous_unit_id: int | None = None
    next_unit_id: int | None = None
    relative_position: int | None = None
    active_measurement_ids: Keyring
    reviewed_area_ids: Keyring | None = None
    reg_model_ids: Keyring
    dect_model_ids: Keyring
    model_count: float
    human_count: int
    current_count: float
    current_ci_lower: float | None = None
    current_ci_upper: float

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def auth_targets(self) -> list[AuthTarget]:
        """Return active measurement, model, and reviewed area authorization targets."""
        from database.object_models.project_management.active_measurements import (
            ActiveMeasurement,
        )
        from database.object_models.project_management.models import Model

        from .images import ReviewedArea

        targets: list[AuthTarget] = [
            (ActiveMeasurement, self.active_measurement_ids),
            (Model, self.reg_model_ids),
            (Model, self.dect_model_ids),
        ]
        if self.reviewed_area_ids is not None:
            targets.append((ReviewedArea, self.reviewed_area_ids))
        return targets


# ---------------------------------------------------------------------------------------------------------------------------


class UpdateAmUnitReq(ResourceRequest):
    """Request schema for updating an active measurement unit."""

    next_unit_id: int | None = None
    previous_unit_id: int | None = None
    relative_position: int | None = None
    human_count: int | None = None
    current_count: float | None = None
    current_ci_lower: float | None = None
    current_ci_upper: float | None = None


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class AmUnit(DBbase):
    """Database entity representing an active measurement unit."""

    am_unit_id: int
    active_measurement_id: int
    reviewed_area_id: int
    reg_model_id: int
    dect_model_id: int
    created_by_user_id: int
    model_count: float
    human_count: int
    current_count: float
    current_ci_lower: float
    current_ci_upper: float
    created: datetime
    modified: datetime
    uuid: UUID
    next_unit_id: int | None = None
    previous_unit_id: int | None = None
    relative_position: int | None = None

    __table__: ClassVar[sql.Identifier] = sql.Identifier("core", "am_units")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("am_unit_id")
    __spice_type__: ClassVar[str | None] = "am_unit"

    # -----------------------------------------------------------------------------------------------------------------------

    class Response(BaseModel):
        """Pydantic response model for serialized AmUnit entities."""

        model_config = ConfigDict(from_attributes=True)

        am_unit_id: int
        next_unit_id: int | None = None
        previous_unit_id: int | None = None
        relative_position: int | None = None
        active_measurement_id: int
        reviewed_area_id: int
        reg_model_id: int
        dect_model_id: int
        created_by_user_id: int
        model_count: float
        human_count: int
        current_count: float
        current_ci_lower: float
        current_ci_upper: float
        created: datetime
        modified: datetime
        uuid: UUID

    Response: ClassVar[type[BaseModel]] = Response

    # -----------------------------------------------------------------------------------------------------------------------

    @classmethod
    def _create(
        cls,
        cursor: Cursor[Self],
        req: CreateAmUnitReq,
        user_key: Keyring,
    ) -> tuple[Self, list[RelationshipUpdate]] | None:

        reviewed_area_key = req.reviewed_area_ids
        if not reviewed_area_key:
            raise ValueError("reviewed_area_ids is required")

        cursor.row_factory = class_row(cls)
        query = sql.SQL("""
            INSERT INTO core.am_units (
                next_unit_id, previous_unit_id, relative_position, active_measurement_id,
                reviewed_area_id, reg_model_id, dect_model_id,
                created_by_user_id, model_count, human_count,
                current_count, current_ci_lower, current_ci_upper
            )
            VALUES (
                %(next_unit_id)s, %(previous_unit_id)s, %(relative_position)s,
                %(active_measurement_id)s,
                %(reviewed_area_id)s, %(reg_model_id)s, %(dect_model_id)s,
                %(created_by_user_id)s, %(model_count)s, %(human_count)s,
                %(current_count)s, %(current_ci_lower)s, %(current_ci_upper)s
            )
            RETURNING *;
        """)

        cursor.execute(
            query,
            {
                **req.model_dump(),
                "next_unit_id": req.next_unit_id,
                "previous_unit_id": req.previous_unit_id,
                "relative_position": req.relative_position,
                "active_measurement_id": req.active_measurement_ids.pkey,
                "reviewed_area_id": reviewed_area_key.pkey,
                "reg_model_id": req.reg_model_ids.pkey,
                "dect_model_id": req.dect_model_ids.pkey,
                "created_by_user_id": user_key.pkey,
                "current_ci_lower": req.current_ci_lower,
            },
        )

        if not (am_unit := cursor.fetchone()):
            return None

        spice_updates = [
            create_spice_update(
                "am_unit",
                am_unit.uuid,
                "active_measurement",
                req.active_measurement_ids.uuid,
                "parent",
            )
        ]

        return am_unit, spice_updates

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict[str, Any]:
        """Serialize AmUnit instance to JSON-compatible dictionary.

        Returns:
            Dictionary representation conforming to AmUnit.Response schema.
        """
        return AmUnit.Response.model_validate(self).model_dump(mode="json")
