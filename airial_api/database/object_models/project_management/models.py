"""Model database models and schemas."""

# ---------------------------------------------------------------------------------------------------------------------------

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self
from uuid import UUID

from authzed.api.v1 import RelationshipUpdate
from psycopg import Cursor, sql
from psycopg.rows import class_row
from pydantic import BaseModel, ConfigDict

from ..base import AuthTarget, DBbase, Keyring, ResourceRequest, create_spice_update
from .projects import Project

# ---------------------------------------------------------------------------------------------------------------------------


class ModelType(StrEnum):
    """Enumeration of model types."""

    DETECTION = "detection"
    REGRESSION = "regression"
    DEPTH_ESTIMATION = "depth estimation"


# ---------------------------------------------------------------------------------------------------------------------------


class CreateModelReq(ResourceRequest):
    """Request schema for creating a model."""

    name: str
    model_type: ModelType
    project_ids: Keyring
    schema_ids: Keyring

    def auth_targets(self) -> list[AuthTarget]:
        """Return parent project and schema authorization targets."""
        from .schemas import Schema

        return [(Project, self.project_ids), (Schema, self.schema_ids)]


# ---------------------------------------------------------------------------------------------------------------------------


class UpdateModelReq(ResourceRequest):
    """Request schema for updating a model."""

    name: str


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class Model(DBbase):
    """Dataclass for representing models from the database."""

    model_id: int
    schema_id: int
    name: str
    model_type: ModelType
    created: datetime
    modified: datetime
    uuid: UUID

    __table__: ClassVar[sql.Identifier] = sql.Identifier("projectmanagement", "models")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("model_id")
    __spice_type__: ClassVar[str | None] = "model"

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    class Response(BaseModel):
        """Response schema for a model."""

        model_config = ConfigDict(from_attributes=True)
        model_id: int
        schema_id: int
        name: str
        model_type: ModelType
        created: datetime
        modified: datetime
        uuid: UUID

    Response: ClassVar[type[BaseModel]] = Response

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    @classmethod
    def _create(cls, cursor: Cursor[Self], req: CreateModelReq) -> tuple[Self, list[RelationshipUpdate]] | None:
        """Create a new model record and project relationship.

        Args:
            cursor: Active database cursor.
            req: Creation request containing model details and parent IDs.

        Returns:
            Optional tuple containing created Model and SpiceDB relationship updates, or None.
        """
        cursor.row_factory = class_row(cls)
        query = sql.SQL("""
            WITH new_model AS (
                INSERT INTO projectmanagement.models (name, model_type, schema_id)
                VALUES (%(name)s, %(model_type)s, %(schema_id)s)
                RETURNING *
            ),
            inserted_link AS (
                INSERT INTO projectmanagement.projects_models (project_id, model_id)
                SELECT %(project_id)s, model_id FROM new_model
            )
            SELECT * FROM new_model;
        """)

        cursor.execute(
            query,
            {
                **req.model_dump(),
                "project_id": req.project_ids.pkey,
                "schema_id": req.schema_ids.pkey,
            },
        )

        if not (model := cursor.fetchone()):
            return None

        spice_updates = [create_spice_update("model", model.uuid, "project", req.project_ids.uuid, "parent")]

        return model, spice_updates

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict:
        """Serialize model to a dictionary.

        Returns:
            dict: Serialized model representation.
        """
        return Model.Response.model_validate(self).model_dump(mode="json")
