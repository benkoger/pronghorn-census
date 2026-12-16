"""Image metadata database models and schemas."""
# TODO: Finish removing endpoints into sub routers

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
from database.object_models.core.images import Image

# ---------------------------------------------------------------------------------------------------------------------------

NO_TRANSECT = -1 # transect_id of an image that is on no flight line.


class CreateImageMetadataReq(ResourceRequest):
    """Request schema for creating image metadata."""

    image_ids: Keyring
    captured_at: datetime
    gps_lon: float
    gps_lat: float
    gps_alt_msl_m: float
    yaw_deg: float
    pitch_deg: float
    fov_deg: float
    terrain_elev_m: float
    agl_m: float
    transect_id: int = NO_TRANSECT

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def auth_targets(self) -> list[AuthTarget]:
        """Return parent image authorization target."""
        return [(Image, self.image_ids)]


# ---------------------------------------------------------------------------------------------------------------------------


class UpdateImageMetadataReq(ResourceRequest):
    """Request schema for updating image metadata."""

    captured_at: datetime | None = None
    gps_lon: float | None = None
    gps_lat: float | None = None
    gps_alt_msl_m: float | None = None
    yaw_deg: float | None = None
    pitch_deg: float | None = None
    fov_deg: float | None = None
    terrain_elev_m: float | None = None
    agl_m: float | None = None
    transect_id: int | None = None


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class ImageMetadata(DBbase):
    """Database representation of image metadata."""

    metadata_id: int
    image_id: int
    captured_at: datetime
    gps_lon: float
    gps_lat: float
    gps_alt_msl_m: float
    yaw_deg: float
    pitch_deg: float
    fov_deg: float
    terrain_elev_m: float
    agl_m: float
    transect_id: int
    created: datetime
    modified: datetime
    uuid: UUID

    __table__: ClassVar[sql.Identifier] = sql.Identifier("core", "image_metadata")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("metadata_id")
    __spice_type__: ClassVar[str | None] = "image_metadata"

    # -----------------------------------------------------------------------------------------------------------------------

    class Response(BaseModel):
        """Response schema for image metadata."""

        model_config = ConfigDict(from_attributes=True)

        metadata_id: int
        image_id: int
        captured_at: datetime
        gps_lon: float
        gps_lat: float
        gps_alt_msl_m: float
        yaw_deg: float
        pitch_deg: float
        fov_deg: float
        terrain_elev_m: float
        agl_m: float
        transect_id: int
        created: datetime
        modified: datetime
        uuid: UUID

    Response: ClassVar[type[BaseModel]] = Response

    # -----------------------------------------------------------------------------------------------------------------------

    @classmethod
    def _create(
        cls, cursor: Cursor[Self], req: CreateImageMetadataReq
    ) -> tuple[Self, list[RelationshipUpdate]] | None:
        cursor.row_factory = class_row(cls)
        query = sql.SQL("""
            INSERT INTO core.image_metadata (
                image_id, captured_at, gps_lon, gps_lat, gps_alt_msl_m,
                yaw_deg, pitch_deg, fov_deg, terrain_elev_m, agl_m, transect_id
            )
            VALUES (
                %(image_id)s, %(captured_at)s, %(gps_lon)s, %(gps_lat)s, %(gps_alt_msl_m)s,
                %(yaw_deg)s, %(pitch_deg)s, %(fov_deg)s, %(terrain_elev_m)s, %(agl_m)s, %(transect_id)s
            )
            RETURNING *;
        """)

        cursor.execute(
            query,
            {
                **req.model_dump(),
                "image_id": req.image_ids.pkey,
            },
        )

        if not (metadata := cursor.fetchone()):
            return None

        spice_updates = [
            create_spice_update(
                "image_metadata",
                metadata.uuid,
                "image",
                req.image_ids.uuid,
                "parent",
            )
        ]

        return metadata, spice_updates

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict[str, Any]:
        """Serialize image metadata to a dictionary.

        Returns:
            Dictionary representation conforming to ImageMetadata.Response schema.
        """
        return ImageMetadata.Response.model_validate(self).model_dump(mode="json")
