"""Base classes, interfaces, and utilities for database object models."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Annotated, Any, ClassVar, NamedTuple, TypeVar
from uuid import UUID

import numpy as np
from authzed.api.v1 import (
    ObjectReference,
    Relationship,
    RelationshipUpdate,
    SubjectReference,
)
from msgpack import packb
from psycopg import Cursor, sql
from pydantic import BaseModel, BeforeValidator

# ---------------------------------------------------------------------------------------------------------------------------

T = TypeVar("T", bound="DBbase")

PrimaryKey = int | UUID

# ---------------------------------------------------------------------------------------------------------------------------


def create_spice_update(
    object_type: str,
    object_id: UUID,
    subject_type: str,
    subject_id: UUID,
    relation: str,
) -> RelationshipUpdate:
    """Create a RelationshipUpdate object for SpiceDB.

    Args:
        object_type: SpiceDB target resource type name.
        object_id: Target resource UUID.
        subject_type: SpiceDB subject resource type name.
        subject_id: Subject resource UUID.
        relation: Name of the relation connecting subject to resource.

    Returns:
        Configured SpiceDB RelationshipUpdate object.
    """
    return RelationshipUpdate(
        operation=RelationshipUpdate.Operation.OPERATION_CREATE,
        relationship=Relationship(
            resource=ObjectReference(object_type=object_type, object_id=str(object_id)),
            relation=relation,
            subject=SubjectReference(
                object=ObjectReference(
                    object_type=subject_type,
                    object_id=str(subject_id),
                )
            ),
        ),
    )


# ---------------------------------------------------------------------------------------------------------------------------


class Keyring(NamedTuple):
    """Dual-ID key pair containing integer primary key and public UUID."""

    pkey: int
    uuid: UUID


# ---------------------------------------------------------------------------------------------------------------------------
# Request inheritance hierarchy


def _ensure_list(value: Any) -> Any:
    """Normalize scalar or empty query values into a list."""
    if isinstance(value, list):
        return value
    if value is None or value == "":
        return []
    return [value]


def _coerce_pk_or_keyring(value: Any) -> Any:
    """Normalize integer, dict/Keyring, or None into an integer primary key."""
    if value is None:
        return None
    if isinstance(value, dict) and "pkey" in value:
        return value["pkey"]
    if hasattr(value, "pkey"):
        return value.pkey
    return int(value)


PrimaryKeyList = Annotated[list[PrimaryKey], BeforeValidator(_ensure_list)]
UUIDList = Annotated[list[UUID], BeforeValidator(_ensure_list)]
PrimaryKeyFromKeyring = Annotated[int | None, BeforeValidator(_coerce_pk_or_keyring)]

AuthValue = PrimaryKey | Keyring | list[Any]
AuthTarget = tuple[type["DBbase"], AuthValue]


class RequestBase(BaseModel):
    """Base class for all API query and body request schemas."""

    def auth_targets(self) -> list[AuthTarget]:
        """Return `(DBbase_cls, id_or_ids)` pairs requiring SpiceDB checks.

        Raises:
            NotImplementedError: When a subclass has not declared its targets.
        """
        raise NotImplementedError(
            f"{type(self).__name__} must implement auth_targets()."
        )


class IdQuery(RequestBase):
    """Base class for query-parameter request schemas."""


class BulkRequest(IdQuery):
    """Request container for filtering or retrieving records by IDs."""

    object_ids: PrimaryKeyList


class ResourceRequest(RequestBase):
    """Base class for single-resource create, update, and action bodies."""


class BatchRequest[ItemT](RequestBase):
    """Typed request container for batch operations over nested items."""

    requests: list[ItemT]

    def auth_targets(self) -> list[AuthTarget]:
        """Collect authorization targets declared by nested request items."""
        targets: list[AuthTarget] = []
        for item in self.requests:
            if isinstance(item, RequestBase):
                targets.extend(item.auth_targets())
        return targets


# ---------------------------------------------------------------------------------------------------------------------------


class DBbase(ABC):
    """Abstract base class for all PostgreSQL database models."""

    __table__: ClassVar[sql.Identifier]
    __pk__: ClassVar[sql.Identifier]
    __spice_type__: ClassVar[str | None] = None

    Response: ClassVar[type[BaseModel]]

    @abstractmethod
    def serialize(self) -> dict:
        """Serialize database entity to dictionary.

        Returns:
            Serialized dictionary representation of the entity.
        """
        ...

    @classmethod
    @abstractmethod
    def _create(cls, cursor: Cursor[T], *args: Any, **kwargs: Any) -> tuple[T, list[RelationshipUpdate]] | None: ...

    def to_cache(self):
        """Serialize database entity to msgpack byte format.

        Returns:
            Packed msgpack bytes.
        """
        return packb(self.serialize())

    def fmt_date(self, dt: datetime | None):
        """Convert datetime object to a string for serialization.

        Args:
            dt: Optional datetime object to format.

        Returns:
            Formatted datetime string, or None if dt is not a datetime.
        """
        return dt.strftime("%Y-%m-%d %H:%M:%S%z") if isinstance(dt, datetime) else None


# ---------------------------------------------------------------------------------------------------------------------------


class Relationbase(ABC):
    """Pure interface for database junction models."""

    __table__: ClassVar[sql.Identifier]
    __key__: tuple[str, ...]

    def to_lookup_dict(self) -> dict[str, Any]:
        """Convert key attributes into query params for base.where().

        Returns:
            Dictionary mapping key column names to entity attribute values.
        """
        return {key: getattr(self, key) for key in self.__key__}


# ---------------------------------------------------------------------------------------------------------------------------


class Box:
    """A Box contains dimensional data for crops and predictions."""

    def __init__(self, top_left: tuple[int, int], bottom_right: tuple[int, int]):
        """Initialize Box with top-left and bottom-right corner coordinates.

        Args:
            top_left: (x, y) coordinates of the top-left corner.
            bottom_right: (x, y) coordinates of the bottom-right corner.
        """
        self.top_left = top_left
        self.bottom_right = bottom_right

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def getCenter(self) -> tuple:
        """Calculate geometric center point of the box.

        Returns:
            Tuple of (center_x, center_y).
        """
        x = np.mean([self.top_left[0], self.bottom_right[0]])
        y = np.mean([self.top_left[1], self.bottom_right[1]])

        return (abs(x), abs(y))

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def getPoints(self) -> list[int]:
        """Return coordinates as [x1, y1, x2, y2].

        Returns:
            List of 4 integer coordinates [x1, y1, x2, y2].
        """
        return [
            self.top_left[0],
            self.top_left[1],
            self.bottom_right[0],
            self.bottom_right[1],
        ]

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def calcIou(self, box_2) -> float:
        """Calculate Intersection-over-Union (IoU) with another Box.

        Args:
            box_2: Another Box instance to calculate overlap against.

        Returns:
            Float IoU score between 0.0 and 1.0.
        """
        # Slightly modified from https://machinelearningspace.com/intersection-over-union-iou-a-comprehensive-guide/
        # Extract bounding boxes coordinates
        x0_A, y0_A, x1_A, y1_A = self.getPoints()
        x0_B, y0_B, x1_B, y1_B = box_2.getPoints()

        # Get the coordinates of the intersection rectangle
        x0_I = max(x0_A, x0_B)
        y0_I = max(y0_A, y0_B)
        x1_I = min(x1_A, x1_B)
        y1_I = min(y1_A, y1_B)
        # Calculate width and height of the intersection area.
        width_I = x1_I - x0_I
        height_I = y1_I - y0_I

        # Handle the negative value width or height of the intersection area
        width_I = max(width_I, 0)
        height_I = max(height_I, 0)
        # Calculate the intersection area:
        intersection = width_I * height_I
        # Calculate the union area:
        width_A, height_A = x1_A - x0_A, y1_A - y0_A
        width_B, height_B = x1_B - x0_B, y1_B - y0_B
        union = (width_A * height_A) + (width_B * height_B) - intersection
        # Calculate the IoU:
        return intersection / union

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict[str, dict[str, int]]:
        """Serialize Box coordinates to dictionary.

        Returns:
            Dictionary with top_left and bottom_right coordinate mappings.
        """
        return {
            "top_left": {"x": self.top_left[0], "y": self.top_left[1]},
            "bottom_right": {"x": self.bottom_right[0], "y": self.bottom_right[1]},
        }


# ---------------------------------------------------------------------------------------------------------------------------


class JunctionRelation(NamedTuple):
    """Container specifying junction table relationships."""

    table_name: str
