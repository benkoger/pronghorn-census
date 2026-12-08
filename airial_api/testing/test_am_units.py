"""Integration and unit tests for the AM Units API endpoints."""

from typing import Any
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from testing_core import APITester

from database.object_models.core.am_units import AmUnit

AM_UNITS_URL = "/api/v1/am-units"
MODEL = {"pkey": 2, "uuid": "f5f4caad-1fd4-46a7-982e-21d396a36d48"}
ACTIVE_MEASUREMENT = {
    "active_measurement_id": 1,
    "uuid": "11111111-1111-4111-8111-111111111111",
}
IMAGE_UUID = "26be495e-3ec2-41c8-ba14-d0b65726bb67"


class TestAmUnits(APITester):
    """Test suite covering the `/api/v1/am-units` REST endpoints.

    Inherits from `APITester` to provide authenticated Flask test clients and
    automatic database transaction rollbacks for isolation.
    """

    @pytest.fixture
    def reviewed_area_keyring(self, auth_client: FlaskClient) -> dict[str, Any]:
        """Fetch an existing reviewed area keyring from the sample image."""
        res = auth_client.get(f"/api/v1/images/{IMAGE_UUID}/crops")
        assert res.status_code == 200
        crops = res.get_json()
        assert crops, "Sample image should contain at least one reviewed area."
        return {"pkey": crops[0]["reviewed_area_id"], "uuid": crops[0]["uuid"]}

    @staticmethod
    def _build_am_unit_payload(
        reviewed_area_keyring: dict[str, Any],
        relative_position: int = 1,
    ) -> dict[str, Any]:
        """Build a valid AmUnit creation payload."""
        return {
            "active_measurement_ids": {
                "pkey": ACTIVE_MEASUREMENT["active_measurement_id"],
                "uuid": ACTIVE_MEASUREMENT["uuid"],
            },
            "reviewed_area_ids": reviewed_area_keyring,
            "reg_model_ids": MODEL,
            "dect_model_ids": MODEL,
            "relative_position": relative_position,
            "model_count": 3.5,
            "human_count": 4,
            "current_count": 120.0,
            "current_ci_lower": 100.0,
            "current_ci_upper": 140.0,
        }

    @pytest.fixture
    def created_am_unit(
        self,
        auth_client: FlaskClient,
        reviewed_area_keyring: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a sample AM unit inside the rolled-back transaction."""
        payload = self._build_am_unit_payload(reviewed_area_keyring)
        res = auth_client.post(AM_UNITS_URL, json=payload)
        assert res.status_code == 201
        return res.get_json()

    # -------------------------------------------------------------------------
    # 1. POST Create AM Unit
    # -------------------------------------------------------------------------

    def test_create_am_unit_success(
        self,
        auth_client: FlaskClient,
        reviewed_area_keyring: dict[str, Any],
    ) -> None:
        """Verify creating an AM unit and validating response schema."""
        payload = self._build_am_unit_payload(
            reviewed_area_keyring, relative_position=2
        )
        response = auth_client.post(AM_UNITS_URL, json=payload)
        assert response.status_code == 201

        data = response.get_json()
        validated: Any = AmUnit.Response.model_validate(data)
        assert (
            validated.active_measurement_id
            == ACTIVE_MEASUREMENT["active_measurement_id"]
        )
        assert validated.reviewed_area_id == reviewed_area_keyring["pkey"]
        assert validated.model_count == 3.5
        assert validated.human_count == 4
        assert validated.relative_position == 2

    def test_create_am_unit_invalid(self, auth_client: FlaskClient) -> None:
        """Verify 400 validation errors for invalid AM unit payloads."""
        assert auth_client.post(AM_UNITS_URL, json={}).status_code == 400
        assert (
            auth_client.post(AM_UNITS_URL, json={"human_count": 2}).status_code == 400
        )

    # -------------------------------------------------------------------------
    # 2. GET AM Unit by ID (UUID & Integer Primary Key)
    # -------------------------------------------------------------------------

    def test_get_am_unit_by_uuid(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify retrieving an AM unit by its public UUID."""
        response = auth_client.get(f"{AM_UNITS_URL}/{created_am_unit['uuid']}")
        assert response.status_code == 200

        data = response.get_json()
        validated: Any = AmUnit.Response.model_validate(data)
        assert str(validated.uuid) == created_am_unit["uuid"]
        assert validated.am_unit_id == created_am_unit["am_unit_id"]

    def test_get_am_unit_by_int_id(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify retrieving an AM unit by its integer primary key."""
        response = auth_client.get(f"{AM_UNITS_URL}/{created_am_unit['am_unit_id']}")
        assert response.status_code == 200

        data = response.get_json()
        validated: Any = AmUnit.Response.model_validate(data)
        assert validated.am_unit_id == created_am_unit["am_unit_id"]
        assert str(validated.uuid) == created_am_unit["uuid"]

    def test_get_am_unit_not_found(self, auth_client: FlaskClient) -> None:
        """Verify 404 responses for non-existent AM unit UUID and integer ID."""
        assert auth_client.get(f"{AM_UNITS_URL}/{uuid4()}").status_code == 404
        assert auth_client.get(f"{AM_UNITS_URL}/999999999").status_code == 404

    # -------------------------------------------------------------------------
    # 3. PATCH Update AM Unit (UUID & Integer Primary Key)
    # -------------------------------------------------------------------------

    def test_update_am_unit_by_uuid(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify updating AM unit metrics by its public UUID."""
        response = auth_client.patch(
            f"{AM_UNITS_URL}/{created_am_unit['uuid']}",
            json={
                "human_count": 9,
                "current_count": 155.0,
                "current_ci_lower": 130.0,
                "current_ci_upper": 180.0,
            },
        )
        assert response.status_code == 200

        data = response.get_json()
        validated: Any = AmUnit.Response.model_validate(data)
        assert validated.human_count == 9
        assert validated.current_count == 155.0

    def test_update_am_unit_by_int_id(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify updating AM unit metrics by its integer primary key."""
        response = auth_client.patch(
            f"{AM_UNITS_URL}/{created_am_unit['am_unit_id']}",
            json={"human_count": 6, "relative_position": 3},
        )
        assert response.status_code == 200

        data = response.get_json()
        validated: Any = AmUnit.Response.model_validate(data)
        assert validated.human_count == 6
        assert validated.relative_position == 3

    def test_update_am_unit_not_found(self, auth_client: FlaskClient) -> None:
        """Verify 404 response when updating a non-existent AM unit."""
        assert (
            auth_client.patch(
                f"{AM_UNITS_URL}/{uuid4()}", json={"human_count": 1}
            ).status_code
            == 404
        )

    # -------------------------------------------------------------------------
    # 4. DELETE AM Unit (UUID & Integer Primary Key)
    # -------------------------------------------------------------------------

    def test_delete_am_unit_by_uuid(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify deleting an AM unit by its public UUID."""
        del_res = auth_client.delete(f"{AM_UNITS_URL}/{created_am_unit['uuid']}")
        assert del_res.status_code == 204
        assert del_res.data == b""

        assert (
            auth_client.get(f"{AM_UNITS_URL}/{created_am_unit['uuid']}").status_code
            == 404
        )

    def test_delete_am_unit_by_int_id(
        self, auth_client: FlaskClient, created_am_unit: dict[str, Any]
    ) -> None:
        """Verify deleting an AM unit by its integer primary key."""
        del_res = auth_client.delete(f"{AM_UNITS_URL}/{created_am_unit['am_unit_id']}")
        assert del_res.status_code == 204
        assert del_res.data == b""

        assert (
            auth_client.get(
                f"{AM_UNITS_URL}/{created_am_unit['am_unit_id']}"
            ).status_code
            == 404
        )

    def test_delete_am_unit_non_existent_idempotent(
        self, auth_client: FlaskClient
    ) -> None:
        """Verify deleting non-existent AM unit IDs succeeds idempotently with 204."""
        assert auth_client.delete(f"{AM_UNITS_URL}/{uuid4()}").status_code == 204
        assert auth_client.delete(f"{AM_UNITS_URL}/999999999").status_code == 204
