"""Integration and unit tests for the Authentication API endpoints."""

import re
from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flask_login import login_user
from testing_core import APITester

from app.decorators import (
    body_permission_required,
    bulk_permission_required,
    query_permission_required,
)
from app.decorators.common import SPICE_BATCH, authorize_targets
from app.extensions import base, cache
from database.object_models.base import BulkRequest, Keyring
from database.object_models.core.am_units import AmUnit, CreateAmUnitReq
from database.object_models.core.image_footprints import (
    CreateImageFootprintReq,
    ImageFootprint,
)
from database.object_models.core.images import Image, UpdateImageReq
from database.object_models.project_management.active_measurements import (
    ActiveMeasurement,
    CreateActiveMeasurement,
)
from database.object_models.user_management.organizations import Organization
from database.object_models.user_management.users import (
    LegacyAuthReq,
    UpdateUserReq,
    User,
)
from testing.mock_spicedb import MockSpiceClient

AUTHORIZE_URL = "/api/v1/authorize"
CALLBACK_URL = "/api/v1/callback"
AUTHENTICATE_URL = "/api/v1/authenticate"
DEAUTHENTICATE_URL = "/api/v1/deauthenticate"
OAUTH_USER_ID = 3
LOCKED_IMAGE_ID = 1047

SEED_IMAGE_ID = 1047
SEED_IMAGE_UUID = "26be495e-3ec2-41c8-ba14-d0b65726bb67"
SEED_HERD_UNIT_ID = 1
SEED_HERD_UNIT_UUID = "4317a307-9595-4116-be11-c7584561dd8d"
SEED_LABEL_ID = 2
SEED_LABEL_UUID = "2d0b8260-4fdb-4fad-b396-3dd983877bf9"
SEED_ORG_ID = 1
SEED_ORG_UUID = "f383aa1c-1bdf-46fb-87f5-ed37effe17bd"
SEED_PROJECT_ID = 1
SEED_PROJECT_UUID = "58bb015b-cc74-45a2-b986-def9173cdf86"
SEED_SCHEMA_ID = 1
SEED_SCHEMA_UUID = "1b9930d5-386d-4132-9afb-e5dbdf43ea23"
SEED_SURVEY_ID = 1
SEED_SURVEY_UUID = "f4c0b5e0-af30-46fa-a276-6169932b6a34"
SEED_MODEL_ID = 2
SEED_MODEL_UUID = "f5f4caad-1fd4-46a7-982e-21d396a36d48"
SEED_REVIEWED_AREA_ID = 203
SEED_REVIEWED_AREA_UUID = "824727fb-d5b1-4407-bd14-5bd970e5e729"
SEED_ANNOTATION_ID = 454
SEED_ANNOTATION_UUID = "777cb4ef-9bb2-44d2-8800-4271e330f6cb"
SEED_PREDICTION_ID = 8837
SEED_PREDICTION_UUID = "8a50321b-0c6f-4ad3-bc23-7396530e6b4b"
SEED_METADATA_ID = 4263
SEED_METADATA_UUID = "806cbb60-1e28-4384-9932-547f6f8e0e0c"

_BULK_IMPORT_EMPTY_PAYLOAD: dict[str, Any] = {
    "reviewed_area_id": SEED_REVIEWED_AREA_UUID,
    "requests": [],
}

_BULK_IMPORT_PAYLOAD: dict[str, Any] = {
    "reviewed_area_id": SEED_REVIEWED_AREA_UUID,
    "requests": [
        {
            "label_id": SEED_LABEL_ID,
            "image_ids": {
                "pkey": SEED_IMAGE_ID,
                "uuid": SEED_IMAGE_UUID,
            },
            "herd_unit_id": SEED_HERD_UNIT_ID,
            "box_tx": 10,
            "box_ty": 10,
            "box_bx": 50,
            "box_by": 50,
            "uuid": "11111111-1111-4111-8111-111111111111",
        }
    ],
}

# Intentionally public or non-API routes excluded from the 401 sweep.
PUBLIC_ENDPOINTS: set[tuple[str, str]] = {
    ("GET", "/static/<path:filename>"),
    ("GET", "/api/v1/healthcheck"),
    ("GET", "/api/v1/bootstrapped"),
    ("GET", "/api/v1/users/check-auth"),
    ("POST", "/api/v1/authenticate"),
    ("GET", "/api/v1/authorize/<string:provider>"),
    ("GET", "/api/v1/callback/<string:provider>"),
    ("POST", "/api/v1/users/super-user"),
    ("GET", "/api/v1/images/prediction_crops/<string:prediction_id>"),
}

_DUMMY_UUID = "00000000-0000-4000-8000-000000000001"


def _format_rule_path(rule_str: str) -> str:
    """Replace Flask URL converter placeholders with valid dummy path segments.

    Args:
        rule_str (str): Raw URL rule string from ``app.url_map``.

    Returns:
        str: Concrete request path matching the rule's parameter converters.
    """
    path = re.sub(r"<int:[^>]+>", "1", rule_str)
    path = re.sub(r"<uuid:[^>]+>", _DUMMY_UUID, path)
    return re.sub(r"<[^>]+>", "test", path)


def all_protected_routes(app: Flask) -> Iterator[tuple[str, str]]:
    """Yield ``(method, path)`` for all non-public routes registered on ``app``.

    Args:
        app (Flask): Configured Flask application instance.

    Yields:
        tuple[str, str]: HTTP method and concrete request path for each protected route.
    """
    seen: set[tuple[str, str]] = set()
    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
            if (method, rule.rule) in PUBLIC_ENDPOINTS:
                continue
            route = (method, _format_rule_path(rule.rule))
            if route not in seen:
                seen.add(route)
                yield route


# Protected routes intentionally enforced only by @login_required or @roles_required (no SpiceDB check).
NON_SPICEDB_ENDPOINTS: set[tuple[str, str]] = {
    ("POST", "/api/v1/bootstrapped"),
    ("POST", "/api/v1/deauthenticate"),
    ("POST", "/api/v1/organizations"),
    ("POST", "/api/v1/images/create-multipart-upload"),
    ("POST", "/api/v1/images/complete-multipart-upload"),
    ("POST", "/api/v1/images/abort-multipart-upload"),
    ("PATCH", "/api/v1/images/close-user-images"),
    ("GET", "/api/v1/projects"),
    ("GET", "/api/v1/roles"),
    ("GET", "/api/v1/roles/<int:role_id>"),
    ("GET", "/api/v1/roles/<uuid:role_id>"),
    ("GET", "/api/v1/users"),
    ("GET", "/api/v1/users/<int:user_id>/organizations"),
    ("GET", "/api/v1/users/<uuid:user_id>/organizations"),
    ("GET", "/api/v1/users/current-user"),
    ("GET", "/api/v1/users/role-check"),
}

# Query strings and JSON bodies for SpiceDB-protected routes without path-only targets.
_SPICEDB_QUERY_SUFFIXES: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/active-measurements/estimate"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/active-measurements/next-unit"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/active-measurements/status"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/active-measurements/tiles"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/active-measurements/upcoming-unit"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/autocropper/batch"): (
        f"?survey_id={SEED_SURVEY_UUID}&herd_unit_id={SEED_HERD_UNIT_UUID}"
        f"&model_id={SEED_MODEL_UUID}&label={SEED_LABEL_ID}"
        "&batch_size=1&min_confidence=0.5"
    ),
    ("GET", "/api/v1/predictions"): f"?object_ids={SEED_PREDICTION_UUID}",
    ("GET", "/api/v1/reviewed-area"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/survey-maps/detections"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/survey-maps/footprints"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/survey-maps/image-crops"): f"?image_id={SEED_IMAGE_UUID}",
    ("GET", "/api/v1/survey-maps/overlay"): f"?image_id={SEED_IMAGE_UUID}",
    ("GET", "/api/v1/verifier/area-needing-reviewed"): f"?survey_id={SEED_SURVEY_UUID}",
    ("GET", "/api/v1/verifier/needing-reviewed"): f"?survey_id={SEED_SURVEY_UUID}",
}

_SPICEDB_JSON_BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/api/v1/active-measurements"): {
        "survey_ids": {"pkey": SEED_SURVEY_ID, "uuid": SEED_SURVEY_UUID},
        "label_ids": {"pkey": SEED_LABEL_ID, "uuid": SEED_LABEL_UUID},
        "random_seed": 7,
    },
    ("POST", "/api/v1/active-measurements/tiles"): {"survey_id": SEED_SURVEY_UUID},
    ("POST", "/api/v1/active-measurements/<int:active_measurement_id>/proposals"): {
        "reviewed_area_ids": [SEED_REVIEWED_AREA_ID],
        "raw": [1.0],
        "proposal": [1.0],
    },
    ("POST", "/api/v1/active-measurements/<uuid:active_measurement_id>/proposals"): {
        "reviewed_area_ids": [SEED_REVIEWED_AREA_ID],
        "raw": [1.0],
        "proposal": [1.0],
    },
    ("POST", "/api/v1/active-measurements/<int:active_measurement_id>/terms"): {
        "habitable_area_m2": 100.0,
    },
    ("POST", "/api/v1/active-measurements/<uuid:active_measurement_id>/terms"): {
        "habitable_area_m2": 100.0,
    },
    ("POST", "/api/v1/annotations"): {
        "label_id": SEED_LABEL_ID,
        "image_ids": {"pkey": SEED_IMAGE_ID, "uuid": SEED_IMAGE_UUID},
        "herd_unit_id": SEED_HERD_UNIT_ID,
        "box_tx": 10,
        "box_ty": 10,
        "box_bx": 50,
        "box_by": 50,
        "uuid": _DUMMY_UUID,
    },
    ("POST", "/api/v1/annotations/bulk-import"): _BULK_IMPORT_PAYLOAD,
    ("PATCH", "/api/v1/annotations/bulk-update"): {
        "reviewed_area_id": SEED_REVIEWED_AREA_UUID,
        "requests": [],
    },
    ("DELETE", "/api/v1/annotations/bulk-delete"): {
        "requests": [{"annotation_id": SEED_ANNOTATION_UUID}],
    },
    ("POST", "/api/v1/autocropper"): {
        "image_id": SEED_IMAGE_UUID,
        "predictions": [],
        "label_ids": [SEED_LABEL_ID],
    },
    ("POST", "/api/v1/herd-units"): {
        "name": "test-hu",
        "project_ids": {"pkey": SEED_PROJECT_ID, "uuid": SEED_PROJECT_UUID},
    },
    ("POST", "/api/v1/image-footprints"): {
        "image_ids": {"pkey": SEED_IMAGE_ID, "uuid": SEED_IMAGE_UUID},
        "bbox_wsen": [-106.0, 41.0, -105.0, 42.0],
        "footprint_partial": False,
        "area_m2": 1000.0,
        "area_geodesic_m2": 1000.0,
        "area_sigma_m2": 1.0,
        "area_q05_m2": 998.0,
        "area_q95_m2": 1002.0,
        "dem_name": "test-dem",
        "georef_status": "ok",
        "n_ties": 10,
        "tie_residual_before_m": 0.5,
        "rmse_h_m": 0.2,
        "rmse_p50_m": 0.1,
        "rmse_p90_m": 0.3,
        "n_checkpoints": 2,
        "pose_delta": [0.0, 0.0, 0.0],
        "pose_sigma": [0.1, 0.1, 0.1],
        "pose_free": ["x"],
        "pose_cond": 1.0,
        "prior_source": "gps",
        "gcps": [],
        "overlay_uri": "s3://bucket/overlay.png",
        "georef_modified": "2024-06-27T18:00:00Z",
    },
    ("POST", "/api/v1/image-metadata"): {
        "image_ids": {"pkey": SEED_IMAGE_ID, "uuid": SEED_IMAGE_UUID},
        "captured_at": "2024-06-27T18:00:00Z",
        "gps_lon": -105.9,
        "gps_lat": 41.2,
        "gps_alt_msl_m": 2500.0,
        "yaw_deg": 0.0,
        "pitch_deg": -90.0,
        "fov_deg": 40.0,
        "terrain_elev_m": 2200.0,
        "agl_m": 300.0,
    },
    ("POST", "/api/v1/images"): {
        "name": "test-img",
        "herd_unit_ids": {"pkey": SEED_HERD_UNIT_ID, "uuid": SEED_HERD_UNIT_UUID},
        "survey_ids": {"pkey": SEED_SURVEY_ID, "uuid": SEED_SURVEY_UUID},
        "img_key": "s3://bucket/test.jpg",
        "image_length_px": 100,
        "image_width_px": 100,
    },
    ("POST", "/api/v1/images/prediction_crops"): {
        "image_id": SEED_IMAGE_UUID,
        "prediction_id": [SEED_PREDICTION_UUID],
    },
    ("POST", "/api/v1/images/presigned-get-url"): {
        "image_id": SEED_IMAGE_UUID,
        "expires_in": 3600,
    },
    ("POST", "/api/v1/images/presigned-put-url"): {
        "image_id": SEED_IMAGE_UUID,
        "upload_id": "upload-1",
        "part_number": 1,
        "chunk_size": 4,
        "chunk_md5": "0000",
    },
    ("POST", "/api/v1/labels"): {
        "schema_ids": {"pkey": SEED_SCHEMA_ID, "uuid": SEED_SCHEMA_UUID},
        "label": 99,
        "name": "test-label",
        "image_link": "https://example.com/label.jpg",
        "color": "#ffffff",
    },
    ("POST", "/api/v1/models"): {
        "name": "test-model",
        "model_type": "detection",
        "project_ids": {"pkey": SEED_PROJECT_ID, "uuid": SEED_PROJECT_UUID},
        "schema_ids": {"pkey": SEED_SCHEMA_ID, "uuid": SEED_SCHEMA_UUID},
    },
    ("POST", "/api/v1/predictions"): {
        "image_ids": {"pkey": SEED_IMAGE_ID, "uuid": SEED_IMAGE_UUID},
        "model_ids": {"pkey": SEED_MODEL_ID, "uuid": SEED_MODEL_UUID},
        "label": 2,
        "score": 0.9,
        "box_tx": 1,
        "box_ty": 1,
        "box_bx": 10,
        "box_by": 10,
    },
    ("POST", "/api/v1/projects"): {
        "name": "test-project",
        "organization_ids": {"pkey": SEED_ORG_ID, "uuid": SEED_ORG_UUID},
    },
    ("POST", "/api/v1/reviewed-area/presigned-get-url"): {
        "reviewed_area_id": SEED_REVIEWED_AREA_UUID,
    },
    ("POST", "/api/v1/schemas"): {
        "name": "test-schema",
        "project_ids": {"pkey": SEED_PROJECT_ID, "uuid": SEED_PROJECT_UUID},
        "model_ids": {"pkey": SEED_MODEL_ID, "uuid": SEED_MODEL_UUID},
    },
    ("POST", "/api/v1/surveys"): {
        "project_ids": {"pkey": SEED_PROJECT_ID, "uuid": SEED_PROJECT_UUID},
        "herd_unit_ids": {"pkey": SEED_HERD_UNIT_ID, "uuid": SEED_HERD_UNIT_UUID},
        "survey_date": "2024-06-27T00:00:00Z",
        "name": "test-survey",
    },
    ("POST", "/api/v1/users"): {
        "username": "test-user",
        "email": "new-user@example.com",
        "password": "secret",
        "organization_id": SEED_ORG_UUID,
    },
    ("PATCH", "/api/v1/users/set-active-organization"): {"org_id": SEED_ORG_UUID},
}


# Endpoints protected by @roles_required(...).
ROLES_REQUIRED_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/api/v1/images/presigned-put-url", None),
    ("POST", "/api/v1/images/create-multipart-upload", None),
    ("POST", "/api/v1/images/complete-multipart-upload", None),
    ("POST", "/api/v1/images/abort-multipart-upload", None),
    ("POST", "/api/v1/organizations", None),
]


def _mock_response(status_code: int, payload: dict[str, Any]) -> MagicMock:
    """Create a mock HTTP response object for requests calls.

    Args:
        status_code (int): HTTP status code returned by the mock response.
        payload (dict[str, Any]): JSON dictionary returned by `.json()`.

    Returns:
        MagicMock: Configured mock response instance.
    """
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    return resp


class TestAuthenticate(APITester):
    """Test suite covering OAuth2 and legacy password authentication endpoints.

    Inherits from `APITester` to provide Flask test clients and automatic
    database transaction rollbacks for isolation.
    """

    # -------------------------------------------------------------------------
    # 1. GET OAuth2 Authorize
    # -------------------------------------------------------------------------

    def test_oauth2_authorize_google_redirects(self, client: FlaskClient) -> None:
        """Verify GET /authorize/google redirects to Google OAuth and sets state.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.get(f"{AUTHORIZE_URL}/google")
        assert response.status_code == 302

        location = response.headers["Location"]
        parsed = urlparse(location)
        assert parsed.netloc == "accounts.google.com"

        params = parse_qs(parsed.query)
        assert params["response_type"] == ["code"]
        assert "state" in params

        with client.session_transaction() as sess:
            assert sess["oauth2_state"] == params["state"][0]

    def test_oauth2_authorize_unknown_provider(self, client: FlaskClient) -> None:
        """Verify 404 response for an unconfigured OAuth2 provider.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.get(f"{AUTHORIZE_URL}/unknown-provider")
        assert response.status_code == 404

    # -------------------------------------------------------------------------
    # 2. GET OAuth2 Callback
    # -------------------------------------------------------------------------

    def test_oauth2_callback_unknown_provider(self, client: FlaskClient) -> None:
        """Verify 404 response when callback provider does not exist.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.get(f"{CALLBACK_URL}/unknown-provider")
        assert response.status_code == 404

    def test_oauth2_callback_provider_error(self, client: FlaskClient) -> None:
        """Verify 500 response when OAuth provider returns an error query param.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.get(
            f"{CALLBACK_URL}/google", query_string={"error": "access_denied"}
        )
        assert response.status_code == 500

    def test_oauth2_callback_invalid_state(self, client: FlaskClient) -> None:
        """Verify 401 response when callback state does not match session state.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        with client.session_transaction() as sess:
            sess["oauth2_state"] = "expected-state"

        response = client.get(
            f"{CALLBACK_URL}/google",
            query_string={"state": "wrong-state", "code": "auth-code"},
        )
        assert response.status_code == 401

    def test_oauth2_callback_missing_code(self, client: FlaskClient) -> None:
        """Verify 401 response when authorization code is missing.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        with client.session_transaction() as sess:
            sess["oauth2_state"] = "valid-state"

        response = client.get(
            f"{CALLBACK_URL}/google", query_string={"state": "valid-state"}
        )
        assert response.status_code == 401

    def test_oauth2_callback_token_exchange_failure(
        self, client: FlaskClient
    ) -> None:
        """Verify 401 response when token exchange fails or omits access token.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        with client.session_transaction() as sess:
            sess["oauth2_state"] = "valid-state"

        with patch(
            "app.routers.authenticate.requests.post",
            return_value=_mock_response(400, {}),
        ):
            res_bad_status = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state", "code": "abc"},
            )
            assert res_bad_status.status_code == 401

        with patch(
            "app.routers.authenticate.requests.post",
            return_value=_mock_response(200, {}),
        ):
            res_no_token = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state", "code": "abc"},
            )
            assert res_no_token.status_code == 401

    def test_oauth2_callback_userinfo_failure_and_user_not_found(
        self, client: FlaskClient
    ) -> None:
        """Verify 401 on userinfo error and 404 when user email is unknown.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        with client.session_transaction() as sess:
            sess["oauth2_state"] = "valid-state"

        with (
            patch(
                "app.routers.authenticate.requests.post",
                return_value=_mock_response(200, {"access_token": "tok"}),
            ),
            patch(
                "app.routers.authenticate.requests.get",
                return_value=_mock_response(401, {}),
            ),
        ):
            res_userinfo_fail = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state", "code": "abc"},
            )
            assert res_userinfo_fail.status_code == 401

        with (
            patch(
                "app.routers.authenticate.requests.post",
                return_value=_mock_response(200, {"access_token": "tok"}),
            ),
            patch(
                "app.routers.authenticate.requests.get",
                return_value=_mock_response(
                    200, {"email": "nonexistent@example.com", "sub": "999"}
                ),
            ),
        ):
            res_no_user = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state", "code": "abc"},
            )
            assert res_no_user.status_code == 404

    def test_oauth2_callback_success_active_and_invited(
        self, client: FlaskClient
    ) -> None:
        """Verify OAuth2 callback logs in existing active and invited users.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        oauth_user = base.get(User, OAUTH_USER_ID)
        assert oauth_user.email is not None
        oauth_email = oauth_user.email

        with client.session_transaction() as sess:
            sess["oauth2_state"] = "valid-state"

        with (
            patch(
                "app.routers.authenticate.requests.post",
                return_value=_mock_response(200, {"access_token": "tok"}),
            ),
            patch(
                "app.routers.authenticate.requests.get",
                return_value=_mock_response(
                    200, {"email": oauth_email, "sub": "google-sub-123"}
                ),
            ),
        ):
            response = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state", "code": "abc"},
            )
            assert response.status_code == 302
            assert client.get("/api/v1/users/check-auth").data == b"true"

        # Reset user to invited state to exercise invited activation branch.
        base.update(User, OAUTH_USER_ID, UpdateUserReq(status="invited"))
        with client.session_transaction() as sess:
            sess["oauth2_state"] = "valid-state-2"

        with (
            patch(
                "app.routers.authenticate.requests.post",
                return_value=_mock_response(200, {"access_token": "tok"}),
            ),
            patch(
                "app.routers.authenticate.requests.get",
                return_value=_mock_response(
                    200, {"email": oauth_email, "sub": "new-sub-456"}
                ),
            ),
        ):
            invited_res = client.get(
                f"{CALLBACK_URL}/google",
                query_string={"state": "valid-state-2", "code": "xyz"},
            )
            assert invited_res.status_code == 302
            updated_user = base.get(User, OAUTH_USER_ID)
            assert updated_user.status == "active"
            assert updated_user.external_auth_id == "new-sub-456"

    # -------------------------------------------------------------------------
    # 3. POST Legacy Email/Password Authentication
    # -------------------------------------------------------------------------

    def test_authenticate_success(self, client: FlaskClient) -> None:
        """Verify valid email and password login succeeds and sets active org.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.post(
            AUTHENTICATE_URL,
            json={"email": "tester@local.host", "password": "Learning2Count"},
        )
        assert response.status_code == 200
        assert response.data == b""
        assert client.get("/api/v1/users/check-auth").data == b"true"

        with client.session_transaction() as sess:
            assert "active_org_uuid" in sess

    def test_authenticate_invalid_credentials(self, client: FlaskClient) -> None:
        """Verify 401 response for unknown email or incorrect password.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        bad_email = client.post(
            AUTHENTICATE_URL,
            json={"email": "nobody@local.host", "password": "Learning2Count"},
        )
        assert bad_email.status_code == 401

        bad_password = client.post(
            AUTHENTICATE_URL,
            json={"email": "tester@local.host", "password": "WrongPassword!"},
        )
        assert bad_password.status_code == 401

    def test_authenticate_without_password_hash(self, client: FlaskClient) -> None:
        """Verify 400 response when user lacks password hash configuration.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        oauth_user = base.get(User, OAUTH_USER_ID)
        assert oauth_user.email is not None
        response = client.post(
            AUTHENTICATE_URL,
            json={"email": oauth_user.email, "password": "any-password"},
        )
        assert response.status_code == 400

    def test_authenticate_invalid_payload(self, client: FlaskClient) -> None:
        """Verify 400 validation error for malformed authentication requests.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        assert client.post(AUTHENTICATE_URL, json={}).status_code == 400
        assert (
            client.post(
                AUTHENTICATE_URL, json={"email": "tester@local.host"}
            ).status_code
            == 400
        )

    # -------------------------------------------------------------------------
    # 4. POST Deauthenticate (Logout)
    # -------------------------------------------------------------------------

    def test_deauthenticate_success_and_releases_locks(
        self, auth_client: FlaskClient
    ) -> None:
        """Verify logout terminates session and releases user image locks.

        Args:
            auth_client (FlaskClient): Authenticated test client fixture.
        """
        current_user_id = auth_client.get("/api/v1/users/current-user").get_json()[
            "user_id"
        ]
        base.update(
            Image,
            LOCKED_IMAGE_ID,
            UpdateImageReq(opened_by_user_id=current_user_id),
        )
        assert base.get(Image, LOCKED_IMAGE_ID).opened_by_user_id == current_user_id

        response = auth_client.post(DEAUTHENTICATE_URL)
        assert response.status_code == 200
        assert response.data == b""
        assert auth_client.get("/api/v1/users/check-auth").data == b"false"
        assert base.get(Image, LOCKED_IMAGE_ID).opened_by_user_id == 0

    def test_deauthenticate_unauthenticated(self, client: FlaskClient) -> None:
        """Verify 401 response when logging out without an active session.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
        """
        response = client.post(DEAUTHENTICATE_URL)
        assert response.status_code == 401

    # -------------------------------------------------------------------------
    # 5. Authorization & Access Control (Table-Driven)
    # -------------------------------------------------------------------------

    @pytest.fixture
    def annotator_client(
        self, client: FlaskClient, app: Flask
    ) -> Generator[FlaskClient]:
        """Provide an authenticated non-admin (annotator) Flask test client.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
            app (Flask): Flask application fixture.

        Yields:
            FlaskClient: Authenticated client session for user_id=3 (annotator).
        """
        with app.app_context():
            user = base.get(User, pk=OAUTH_USER_ID)
            default_org = base.get(Organization, pk=user.default_org_id)
            org_uuid = str(default_org.uuid)
            cache.delete(f"user_{user.uuid}")

        with client.session_transaction() as sess:
            sess["_user_id"] = str(user.uuid)
            sess["_fresh"] = True
            sess["active_org_uuid"] = org_uuid
            sess[f"org_{org_uuid}"] = default_org.to_cache()

        yield client

    def test_unauthenticated_protected_endpoints(
        self, client: FlaskClient, app: Flask
    ) -> None:
        """Verify all non-public endpoints reject unauthenticated requests with 401.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
            app (Flask): Flask application fixture providing ``url_map``.
        """
        routes = list(all_protected_routes(app))
        assert routes, "Expected protected routes in app.url_map"

        failures: list[str] = []
        for method, path in routes:
            payload = (
                _BULK_IMPORT_EMPTY_PAYLOAD
                if path == "/api/v1/annotations/bulk-import"
                else None
            )
            response = client.open(path, method=method, json=payload)
            if response.status_code != 401:
                failures.append(
                    f"{method} {path} returned {response.status_code}, expected 401"
                )
        assert not failures, "\n".join(failures)

    def _seed_ephemeral_resources(self, app: Flask) -> dict[str, Any]:
        """Insert one record for each table empty in test_seed.sql inside the rolled-back tx."""
        with app.app_context():
            am = base.insert(
                ActiveMeasurement,
                CreateActiveMeasurement(
                    survey_ids=Keyring(SEED_SURVEY_ID, UUID(SEED_SURVEY_UUID)),
                    label_ids=Keyring(SEED_LABEL_ID, UUID(SEED_LABEL_UUID)),
                    random_seed=7,
                ),
            )
            user = base.get(User, 1)
            unit = base.insert(
                AmUnit,
                CreateAmUnitReq(
                    active_measurement_ids=Keyring(am.active_measurement_id, am.uuid),
                    reviewed_area_ids=Keyring(
                        SEED_REVIEWED_AREA_ID, UUID(SEED_REVIEWED_AREA_UUID)
                    ),
                    reg_model_ids=Keyring(SEED_MODEL_ID, UUID(SEED_MODEL_UUID)),
                    dect_model_ids=Keyring(SEED_MODEL_ID, UUID(SEED_MODEL_UUID)),
                    model_count=1.0,
                    human_count=1,
                    current_count=1.0,
                    current_ci_upper=2.0,
                ),
                Keyring(user.user_id, user.uuid),
            )
            footprint = base.insert(
                ImageFootprint,
                CreateImageFootprintReq(
                    image_ids=Keyring(SEED_IMAGE_ID, UUID(SEED_IMAGE_UUID)),
                    bbox_wsen=[-106.0, 41.0, -105.0, 42.0],
                    footprint_partial=False,
                    area_m2=1000.0,
                    area_geodesic_m2=1000.0,
                    area_sigma_m2=1.0,
                    area_q05_m2=998.0,
                    area_q95_m2=1002.0,
                    dem_name="test-dem",
                    georef_status="ok",
                    n_ties=10,
                    tie_residual_before_m=0.5,
                    rmse_h_m=0.2,
                    rmse_p50_m=0.1,
                    rmse_p90_m=0.3,
                    n_checkpoints=2,
                    pose_delta=[0.0, 0.0, 0.0],
                    pose_sigma=[0.1, 0.1, 0.1],
                    pose_free=["x"],
                    pose_cond=1.0,
                    prior_source="gps",
                    gcps=[],
                    overlay_uri="s3://bucket/overlay.png",
                    georef_modified=datetime(2024, 6, 27, 18, 0, tzinfo=UTC),
                ),
            )
        return {
            "active_measurement_id": (am.active_measurement_id, str(am.uuid)),
            "am_unit_id": (unit.am_unit_id, str(unit.uuid)),
            "annotation_id": (SEED_ANNOTATION_ID, SEED_ANNOTATION_UUID),
            "footprint_id": (footprint.footprint_id, str(footprint.uuid)),
            "herd_unit_id": (SEED_HERD_UNIT_ID, SEED_HERD_UNIT_UUID),
            "image_id": (SEED_IMAGE_ID, SEED_IMAGE_UUID),
            "label_id": (SEED_LABEL_ID, SEED_LABEL_UUID),
            "metadata_id": (SEED_METADATA_ID, SEED_METADATA_UUID),
            "model_id": (SEED_MODEL_ID, SEED_MODEL_UUID),
            "prediction_id": (SEED_PREDICTION_ID, SEED_PREDICTION_UUID),
            "project_id": (SEED_PROJECT_ID, SEED_PROJECT_UUID),
            "reviewed_area_id": (SEED_REVIEWED_AREA_ID, SEED_REVIEWED_AREA_UUID),
            "schema_id": (SEED_SCHEMA_ID, SEED_SCHEMA_UUID),
            "survey_id": (SEED_SURVEY_ID, SEED_SURVEY_UUID),
        }

    def test_spicedb_permission_denied_all_protected_routes(
        self,
        auth_client: FlaskClient,
        app: Flask,
    ) -> None:
        """Walk every non-public SpiceDB route and assert 401 when SpiceDB denies access.

        Args:
            auth_client (FlaskClient): Authenticated admin test client fixture.
            app (Flask): Flask application fixture providing ``url_map``.
        """
        param_values = self._seed_ephemeral_resources(app)
        spice_client = cast(MockSpiceClient, base._spice_client)

        def format_path(rule_str: str) -> str:
            def replace_param(match: re.Match[str]) -> str:
                conv, name = match.group(1), match.group(2)
                int_val, uuid_val = param_values[name]
                return str(int_val) if conv == "int" else uuid_val

            return re.sub(r"<(int|uuid|string):([^>]+)>", replace_param, rule_str)

        failures: list[str] = []
        for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
            for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
                key = (method, rule.rule)
                if key in PUBLIC_ENDPOINTS or key in NON_SPICEDB_ENDPOINTS:
                    continue

                path = format_path(rule.rule) + _SPICEDB_QUERY_SUFFIXES.get(key, "")
                payload = _SPICEDB_JSON_BODIES.get(key)
                if key == ("POST", "/api/v1/am-units"):
                    am_id, am_uuid = param_values["active_measurement_id"]
                    payload = {
                        "active_measurement_ids": {"pkey": am_id, "uuid": am_uuid},
                        "reviewed_area_ids": {
                            "pkey": SEED_REVIEWED_AREA_ID,
                            "uuid": SEED_REVIEWED_AREA_UUID,
                        },
                        "reg_model_ids": {"pkey": SEED_MODEL_ID, "uuid": SEED_MODEL_UUID},
                        "dect_model_ids": {
                            "pkey": SEED_MODEL_ID,
                            "uuid": SEED_MODEL_UUID,
                        },
                        "model_count": 1.0,
                        "human_count": 1,
                        "current_count": 1.0,
                        "current_ci_upper": 2.0,
                    }

                with spice_client.denied():
                    response = auth_client.open(path, method=method, json=payload)

                if response.status_code != 401:
                    failures.append(
                        f"{method} {rule.rule} ({path}) returned {response.status_code}, expected 401"
                    )

        assert not failures, "\n".join(failures)

    def test_spicedb_targeted_resource_denial(self, auth_client: FlaskClient) -> None:
        """Verify MockSpiceClient can deny one resource while permitting others.

        Args:
            auth_client (FlaskClient): Authenticated admin test client fixture.
        """
        spice_client = cast(MockSpiceClient, base._spice_client)
        with spice_client.denied_for(resource_ids=[SEED_IMAGE_UUID]):
            denied_res = auth_client.get(f"/api/v1/images/{SEED_IMAGE_ID}")
            allowed_res = auth_client.get(f"/api/v1/herd-units/{SEED_HERD_UNIT_ID}")

        assert denied_res.status_code == 401
        assert allowed_res.status_code == 200

    @pytest.mark.parametrize("method, path, payload", ROLES_REQUIRED_ENDPOINTS)
    def test_roles_required_denied_for_non_admin(
        self,
        annotator_client: FlaskClient,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
    ) -> None:
        """Verify @roles_required endpoints return 403 for non-privileged users.

        Args:
            annotator_client (FlaskClient): Authenticated annotator client fixture.
            method (str): HTTP method to issue.
            path (str): Target endpoint path.
            payload (dict[str, Any] | None): Optional JSON body for the request.
        """
        response = annotator_client.open(path, method=method, json=payload)
        assert response.status_code == 403, (
            f"{method} {path} returned {response.status_code}, expected 403"
        )

    def test_create_organization_requires_root_role(
        self, auth_client: FlaskClient
    ) -> None:
        """Verify POST /api/v1/organizations denies non-root admins with 403."""
        response = auth_client.post(
            "/api/v1/organizations", json={"name": "Unauthorized Org"}
        )
        assert response.status_code == 403

    def test_request_base_requires_auth_targets_implementation(self) -> None:
        """Verify RequestBase subclasses without auth_targets() raise NotImplementedError."""
        req = LegacyAuthReq(email="tester@local.host", password="pw")
        with pytest.raises(NotImplementedError):
            req.auth_targets()

    def test_permission_decorators_error_on_missing_or_invalid_models(
        self, app: Flask
    ) -> None:
        """Verify permission decorators raise 500 instead of skipping invalid requests."""
        with app.test_request_context("/"):
            for dec in (
                query_permission_required("access"),
                body_permission_required("access"),
                bulk_permission_required("access", Image),
            ):
                fn = dec(lambda **kw: ("ok", 200))
                with pytest.raises(Exception) as exc_info:
                    fn()
                assert getattr(exc_info.value, "code", None) == 500

            with pytest.raises(Exception) as exc_info:
                body_permission_required("access")(lambda **kw: ("ok", 200))(
                    body={"not": "a RequestBase"}
                )
            assert getattr(exc_info.value, "code", None) == 500

            bulk_no_cls = bulk_permission_required("access")(lambda **kw: ("ok", 200))
            with pytest.raises(Exception) as exc_info:
                bulk_no_cls(query=BulkRequest(object_ids=[SEED_IMAGE_ID]))
            assert getattr(exc_info.value, "code", None) == 500

            with pytest.raises(Exception) as exc_info:
                authorize_targets([(User, SEED_IMAGE_ID)], permission="access")
            assert getattr(exc_info.value, "code", None) == 500

            with pytest.raises(Exception) as exc_info:
                authorize_targets([(Image, None)], permission="access")
            assert getattr(exc_info.value, "code", None) == 500

    def test_authorize_targets_chunks_spicedb_checks(self, app: Flask) -> None:
        """Verify authorize_targets batches SpiceDB checks in SPICE_BATCH chunks."""
        uuids = [UUID(int=i + 1) for i in range(SPICE_BATCH * 2 + 5)]
        with app.app_context():
            user = base.get(User, 1)
            with app.test_request_context("/"):
                login_user(user)
                with (
                    patch.object(
                        base,
                        "bulk_get",
                        return_value=[MagicMock(uuid=u) for u in uuids],
                    ),
                    patch.object(
                        base,
                        "bulk_check_permission",
                        wraps=base.bulk_check_permission,
                    ) as mock_check,
                ):
                    authorize_targets([(Image, uuids)], permission="access")

        assert mock_check.call_count == 3
        assert [len(call.args[0]) for call in mock_check.call_args_list] == [
            SPICE_BATCH,
            SPICE_BATCH,
            5,
        ]
