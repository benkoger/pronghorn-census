"""User database models and schemas."""

# ---------------------------------------------------------------------------------------------------------------------------

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from flask_login import UserMixin
from msgpack import packb
from psycopg import sql
from pydantic import BaseModel, ConfigDict

from ..base import AuthTarget, DBbase, IdQuery, RequestBase, ResourceRequest
from .organizations import Organization

# ---------------------------------------------------------------------------------------------------------------------------


class UserStatus(StrEnum):
    """Enumeration of user statuses."""

    ACTIVE = "active"
    INVITED = "invited"
    DISABLED = "disabled"


# ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class User(UserMixin, DBbase):
    """Database representation of a user."""

    user_id: int
    username: str
    email: str
    external_auth_id: str
    external_auth_provider: str
    status: UserStatus
    created: datetime
    modified: datetime
    last_login: datetime
    uuid: UUID
    default_org_id: int
    password_hash: str
    roles: list[str] | None = None
    locale: str | None = None
    id: str = field(init=False)

    __table__: ClassVar[sql.Identifier] = sql.Identifier("usermanagement", "users")
    __pk__: ClassVar[sql.Identifier] = sql.Identifier("user_id")

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    class Response(BaseModel):
        """Response schema for a user."""

        model_config = ConfigDict(from_attributes=True)

        user_id: int
        username: str
        email: str
        status: UserStatus
        created: datetime
        modified: datetime
        last_login: datetime
        locale: str | None
        default_org_id: int
        uuid: UUID

    Response: ClassVar[type[BaseModel]] = Response

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    def __post_init__(self):
        """Initialize string ID from UUID."""
        self.id = str(self.uuid)

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def getId(self) -> str:
        """Return the user ID string.

        Returns:
            str: String representation of the user UUID.
        """
        return self.id

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def hasRole(self, role_name: str) -> bool:
        """Check if the user has a specific role.

        Args:
            role_name: Name of the role to check.

        Returns:
            bool: True if the user has the role, False otherwise.
        """
        return role_name in self.roles if self.roles else False

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    @classmethod
    def _create(cls, *args, **kwargs):
        """Stubbed to satisfy DBbase ABC contract.

        Args:
            *args: Positional arguments.
            **kwargs: Keyword arguments.

        Raises:
            NotImplementedError: Always raised since base._insert should be used.
        """
        raise NotImplementedError("Use base._insert(User, ...) for record creation.")

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def serialize(self) -> dict:
        """Serialize user model to a dictionary.

        Returns:
            dict: Serialized user representation.
        """
        return User.Response.model_validate(self).model_dump(mode="json")

    # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

    def to_cache(self) -> bytes:
        """Serialize user model to packed msgpack bytes for caching.

        Returns:
            bytes: Msgpack-encoded user state.
        """
        return packb(
            {
                **self.serialize(),
                "external_auth_id": self.external_auth_id,
                "external_auth_provider": self.external_auth_provider,
                "roles": self.roles,
                "default_org_id": self.default_org_id,
                "password_hash": self.password_hash,
            }
        )


# ---------------------------------------------------------------------------------------------------------------------------


class CreateUserReq(ResourceRequest):
    """Request schema for creating a user."""

    username: str
    email: str
    password: str
    external_auth_id: str | None = None
    external_auth_provider: str | None = None
    status: UserStatus | None = UserStatus.INVITED
    locale: str | None = "en/us"
    organization_id: UUID | None = None
    role_ids: list[UUID] | None = None

    def auth_targets(self) -> list[AuthTarget]:
        """Return optional organization authorization target."""
        if self.organization_id is None:
            return []
        return [(Organization, self.organization_id)]


# ---------------------------------------------------------------------------------------------------------------------------


class UpdateUserReq(ResourceRequest):
    """Request schema for updating a user."""

    username: str | None = None
    last_login: datetime | None = None
    status: UserStatus | None = None
    external_auth_provider: str | None = None
    external_auth_id: str | None = None


# ---------------------------------------------------------------------------------------------------------------------------


class LegacyAuthReq(RequestBase):
    """Request schema for legacy email/password authentication."""

    email: str
    password: str


# ---------------------------------------------------------------------------------------------------------------------------


class RoleNameQuery(RequestBase):
    """Query parameters for role lookup."""

    role_name: str


# ---------------------------------------------------------------------------------------------------------------------------


class UserQuery(IdQuery):
    """Query parameters for user lookup by organization."""

    organization_id: UUID

    def auth_targets(self) -> list[AuthTarget]:
        """Return target organization for user lookup."""
        return [(Organization, self.organization_id)]


# ---------------------------------------------------------------------------------------------------------------------------


class SetActiveOrgReq(ResourceRequest):
    """Request schema for setting the active organization."""

    org_id: int | UUID

    def auth_targets(self) -> list[AuthTarget]:
        """Return target organization to activate."""
        return [(Organization, self.org_id)]
