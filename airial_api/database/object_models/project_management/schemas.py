"""Schema database models and schemas."""

# ---------------------------------------------------------------------------------------------------------------------------

from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar, Self
from uuid import UUID

from authzed.api.v1 import RelationshipUpdate
from psycopg import Cursor, sql
from psycopg.rows import class_row
from pydantic import BaseModel, ConfigDict

from ..base import AuthTarget, DBbase, Keyring, ResourceRequest, create_spice_update
from .projects import Project

# ---------------------------------------------------------------------------------------------------------------------------


class createSchemaReq(ResourceRequest):
    """Request schema for creating a schema."""

    name: str
    project_ids: Keyring
    model_ids: Keyring

    def auth_targets(self) -> list[AuthTarget]:
        """Return parent project and model authorization targets."""
        from .models import Model

        return [(Project, self.project_ids), (Model, self.model_ids)]


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class Schema(DBbase):
    """Dataclass for representing schemas from the database."""

    schema_id: int
    name: str
    created: datetime
    modified: datetime
    uuid: UUID

    __table__: ClassVar[sql.Identifier] = sql.Identifier("projectmanagement", "schemas")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("schema_id")
    __spice_type__: ClassVar[str | None] = "schema"

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    class Response(BaseModel):
        """Response schema for a schema."""

        model_config = ConfigDict(from_attributes=True)

        schema_id: int
        name: str
        created: datetime
        modified: datetime
        uuid: UUID

    Response: ClassVar[type[BaseModel]] = Response

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    @classmethod
    def _create(cls, cursor: Cursor[Self], req: createSchemaReq) -> tuple[Self, list[RelationshipUpdate]] | None:
        """Create a new schema record and project link.

        Args:
            cursor: Active database cursor.
            req: Schema creation request containing name, project IDs, and model IDs.

        Returns:
            Optional tuple containing created Schema and SpiceDB relationship updates, or None.
        """
        cursor.row_factory = class_row(cls)
        query = sql.SQL("""
            WITH new_schema AS (
                INSERT INTO projectmanagement.schemas (name)
                VALUES (%(name)s)
                RETURNING *
            ),
            inserted_link AS (
                INSERT INTO projectmanagement.projects_schemas (project_id, schema_id)
                SELECT %(project_id)s, schema_id FROM new_schema
            )
            SELECT * FROM new_schema;
        """)

        cursor.execute(query, {**req.model_dump(), "project_id": req.project_ids.pkey})

        if not (schema := cursor.fetchone()):
            return None

        spice_updates = [create_spice_update("schema", schema.uuid, "model", req.model_ids.uuid, "parent")]

        return schema, spice_updates

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict:
        """Serialize schema model to a dictionary.

        Returns:
            dict: Serialized schema representation.
        """
        return Schema.Response.model_validate(self).model_dump(mode="json")
