"""Prediction database models and schemas."""

# ---------------------------------------------------------------------------------------------------------------------------

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Self
from uuid import UUID

from authzed.api.v1 import RelationshipUpdate
from psycopg import Cursor, sql
from psycopg.rows import class_row
from pydantic import BaseModel, ConfigDict, field_validator

from ..base import (
    AuthTarget,
    Box,
    DBbase,
    Keyring,
    ResourceRequest,
    create_spice_update,
)

# ---------------------------------------------------------------------------------------------------------------------------


class CreatePredictionReq(ResourceRequest):
    """Request schema for creating a single prediction."""

    image_ids: Keyring
    model_ids: Keyring
    label: int
    score: float
    box_tx: int
    box_ty: int
    box_bx: int
    box_by: int

    def auth_targets(self) -> list[AuthTarget]:
        """Return image and model authorization targets."""
        from database.object_models.project_management.models import Model

        from .images import Image

        return [(Image, self.image_ids), (Model, self.model_ids)]


# ---------------------------------------------------------------------------------------------------------------------------


class UpdatePredictionReq(ResourceRequest):
    """Request schema for updating an existing prediction."""

    reviewed_by_user_id: int | None = None
    label: int | None = None
    score: float | None = None
    box_tx: int | None = None
    box_ty: int | None = None
    box_bx: int | None = None
    box_by: int | None = None


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class Prediction(DBbase):
    """Dataclass representing a model prediction in the database."""

    pred_id: int
    image_id: int
    model_id: int
    label: int
    score: float
    box_tx: int
    box_ty: int
    box_bx: int
    box_by: int
    created: datetime | None
    reviewed_by_user_id: int
    uuid: UUID
    dimensions: "Box" = field(init=False)

    __table__: ClassVar[sql.Identifier] = sql.Identifier("core", "predictions")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("pred_id")
    __spice_type__: ClassVar[str | None] = "prediction"

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def __post_init__(self):
        """Initialize bounding box dimensions from corner coordinates."""
        self.dimensions = Box((self.box_tx, self.box_ty), (self.box_bx, self.box_by))

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    class Response(BaseModel):
        """Response schema for a prediction."""

        model_config = ConfigDict(from_attributes=True)

        pred_id: int
        score: float
        label: int
        dimensions: dict[str, dict[str, int]]
        uuid: UUID

        @field_validator("dimensions", mode="before")
        @classmethod
        def transform_box(cls, value: Any) -> dict[str, dict[str, int]]:
            """Transform a Box instance into its serialized dictionary representation.

            Args:
                value: Box instance or raw dictionary representation.

            Returns:
                Dictionary with top_left and bottom_right coordinate mappings.
            """
            if isinstance(value, Box):
                return value.serialize()
            return value

    Response: ClassVar[type[BaseModel]] = Response

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    @classmethod
    def _create(cls, cursor: Cursor[Self], req: CreatePredictionReq) -> tuple[Self, list[RelationshipUpdate]] | None:
        """Insert a new prediction record and generate SpiceDB relationship update.

        Args:
            cursor: Database cursor.
            req: Prediction creation request payload.

        Returns:
            Tuple of created Prediction instance and list of SpiceDB relationship updates,
            or None if insertion failed.
        """
        cursor.row_factory = class_row(cls)
        query = sql.SQL("""
			INSERT INTO core.predictions (
				image_id, model_id, label, score, box_tx, box_ty, box_bx, box_by
			)
			VALUES (
				%(image_id)s, %(model_id)s, %(label)s, %(score)s, %(box_tx)s, %(box_ty)s, %(box_bx)s, %(box_by)s
			)
			RETURNING *;

			""")

        cursor.execute(
            query,
            {
                **req.model_dump(),
                "image_id": req.image_ids.pkey,
                "model_id": req.model_ids.pkey,
            },
        )

        if not (prediction := cursor.fetchone()):
            return None

        spice_updates = [
            create_spice_update(
                "prediction",
                prediction.uuid,
                "image",
                req.image_ids.uuid,
                "parent",
            )
        ]
        return prediction, spice_updates

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict[str, Any]:
        """Serialize prediction instance to a dictionary.

        Returns:
            JSON-serializable dictionary representation of the prediction.
        """
        return Prediction.Response.model_validate(self).model_dump(mode="json")
