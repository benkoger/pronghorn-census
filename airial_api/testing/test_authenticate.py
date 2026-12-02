"""Integration and unit tests for the Authentication API endpoints."""

from collections.abc import Generator
from typing import Any, cast
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from flask import Flask
from flask.testing import FlaskClient
from testing_core import APITester

from app.extensions import base, cache
from database.object_models.core.images import Image, UpdateImageReq
from database.object_models.user_management.organizations import Organization
from database.object_models.user_management.users import UpdateUserReq, User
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
SEED_REVIEWED_AREA_UUID = "824727fb-d5b1-4407-bd14-5bd970e5e729"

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

# Endpoints protected by @login_required + (@permission_required or @roles_required).
PROTECTED_ENDPOINTS: list[tuple[str, str]] = [
    ("GET", "/api/v1/active-measurements/next-unit"),
    ("GET", "/api/v1/active-measurements/estimate"),
    ("GET", "/api/v1/active-measurements/status"),
    ("GET", "/api/v1/active-measurements/tiles"),
    ("GET", "/api/v1/active-measurements/1/proposals"),
    ("GET", "/api/v1/active-measurements/1"),
    ("GET", "/api/v1/active-measurements/1/am-units"),
    ("POST", "/api/v1/active-measurements"),
    ("POST", "/api/v1/active-measurements/tiles"),
    ("POST", "/api/v1/active-measurements/1/proposals"),
    ("POST", "/api/v1/active-measurements/1/terms"),
    ("PATCH", "/api/v1/active-measurements/1"),
    ("DELETE", "/api/v1/active-measurements/1"),
    ("GET", "/api/v1/am-units/1"),
    ("POST", "/api/v1/am-units"),
    ("PATCH", "/api/v1/am-units/1"),
    ("DELETE", "/api/v1/am-units/1"),
    ("POST", "/api/v1/annotations"),
    ("POST", "/api/v1/annotations/bulk-import"),
    ("PATCH", "/api/v1/annotations/1"),
    ("PATCH", "/api/v1/annotations/bulk-update"),
    ("DELETE", "/api/v1/annotations/1"),
    ("DELETE", "/api/v1/annotations/bulk-delete"),
    ("GET", "/api/v1/autocropper/batch"),
    ("POST", "/api/v1/autocropper"),
    ("GET", "/api/v1/verifier/area-needing-reviewed"),
    ("GET", "/api/v1/verifier/needing-reviewed"),
    ("GET", "/api/v1/herd-units/1"),
    ("GET", "/api/v1/herd-units/1/surveys"),
    ("POST", "/api/v1/herd-units"),
    ("DELETE", "/api/v1/herd-units/1"),
    ("GET", "/api/v1/image-footprints/1"),
    ("POST", "/api/v1/image-footprints"),
    ("PATCH", "/api/v1/image-footprints/1"),
    ("DELETE", "/api/v1/image-footprints/1"),
    ("GET", "/api/v1/image-metadata/1"),
    ("POST", "/api/v1/image-metadata"),
    ("PATCH", "/api/v1/image-metadata/1"),
    ("DELETE", "/api/v1/image-metadata/1"),
    ("GET", "/api/v1/images/1047"),
    ("GET", "/api/v1/images/1047/predictions"),
    ("GET", "/api/v1/images/1047/metadata"),
    ("GET", "/api/v1/images/1047/footprints"),
    ("GET", "/api/v1/images/1047/annotations"),
    ("POST", "/api/v1/images"),
    ("POST", "/api/v1/images/presigned-get-url"),
    ("POST", "/api/v1/images/presigned-put-url"),
    ("POST", "/api/v1/images/create-multipart-upload"),
    ("POST", "/api/v1/images/complete-multipart-upload"),
    ("POST", "/api/v1/images/abort-multipart-upload"),
    ("POST", "/api/v1/images/prediction_crops"),
    ("PATCH", "/api/v1/images/1047"),
    ("PATCH", "/api/v1/images/close-user-images"),
    ("DELETE", "/api/v1/images/1047"),
    ("POST", "/api/v1/labels"),
    ("DELETE", "/api/v1/labels/1"),
    ("GET", "/api/v1/models/1"),
    ("GET", "/api/v1/models/1/json"),
    ("GET", "/api/v1/models/1/json/train"),
    ("GET", "/api/v1/models/1/json/val"),
    ("GET", "/api/v1/models/1/weights"),
    ("GET", "/api/v1/models/1/config"),
    ("GET", "/api/v1/models/1/readme"),
    ("GET", "/api/v1/models/1/schema"),
    ("POST", "/api/v1/models"),
    ("POST", "/api/v1/models/1/train"),
    ("POST", "/api/v1/models/1/val"),
    ("POST", "/api/v1/models/1/weights"),
    ("POST", "/api/v1/models/1/readme"),
    ("PUT", "/api/v1/models/1"),
    ("PUT", "/api/v1/models/1/train"),
    ("PUT", "/api/v1/models/1/val"),
    ("POST", "/api/v1/models/1/config"),
    ("PATCH", "/api/v1/models/1"),
    ("DELETE", "/api/v1/models/1"),
    ("POST", "/api/v1/organizations"),
    ("GET", "/api/v1/predictions"),
    ("GET", "/api/v1/predictions/1"),
    ("POST", "/api/v1/predictions"),
    ("GET", "/api/v1/projects"),
    ("GET", "/api/v1/projects/1"),
    ("GET", "/api/v1/projects/1/models"),
    ("GET", "/api/v1/projects/1/herd-units"),
    ("GET", "/api/v1/projects/1/surveys"),
    ("GET", "/api/v1/projects/1/schemas"),
    ("POST", "/api/v1/projects"),
    ("DELETE", "/api/v1/projects/1"),
    ("GET", "/api/v1/reviewed-area"),
    ("GET", "/api/v1/reviewed-area/1"),
    ("GET", "/api/v1/reviewed-area/1/annotations"),
    ("POST", "/api/v1/reviewed-area/presigned-get-url"),
    ("PATCH", "/api/v1/reviewed-area/1"),
    ("PATCH", "/api/v1/reviewed-area/1/set-reviewed"),
    ("GET", "/api/v1/roles"),
    ("GET", "/api/v1/roles/1"),
    ("GET", "/api/v1/schemas/1/labels"),
    ("GET", "/api/v1/schemas/1/models"),
    ("POST", "/api/v1/schemas"),
    ("DELETE", "/api/v1/schemas/1"),
    ("GET", "/api/v1/survey-maps/footprints"),
    ("GET", "/api/v1/survey-maps/detections"),
    ("GET", "/api/v1/survey-maps/overlay"),
    ("GET", "/api/v1/survey-maps/image-crops"),
    ("GET", "/api/v1/surveys/1"),
    ("GET", "/api/v1/surveys/1/annotations"),
    ("GET", "/api/v1/surveys/1/herd-units"),
    ("GET", "/api/v1/surveys/1/images"),
    ("GET", "/api/v1/surveys/1/annotated_images"),
    ("POST", "/api/v1/surveys"),
    ("PATCH", "/api/v1/surveys/1"),
    ("DELETE", "/api/v1/surveys/1"),
    ("GET", "/api/v1/users"),
    ("POST", "/api/v1/users"),
    ("PATCH", "/api/v1/users/set-active-organization"),
]

# Endpoints where @permission_required("access") or explicit check_permission
# resolves a resource identifier in check_exist and queries SpiceDB.
SPICEDB_PERMISSION_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", f"/api/v1/herd-units/{SEED_HERD_UNIT_ID}", None),
    ("GET", f"/api/v1/herd-units/{SEED_HERD_UNIT_UUID}", None),
    ("GET", f"/api/v1/herd-units/{SEED_HERD_UNIT_ID}/surveys", None),
    ("GET", f"/api/v1/herd-units/{SEED_HERD_UNIT_UUID}/surveys", None),
    ("DELETE", f"/api/v1/herd-units/{SEED_HERD_UNIT_ID}", None),
    ("DELETE", f"/api/v1/herd-units/{SEED_HERD_UNIT_UUID}", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_ID}", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_UUID}", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_ID}/predictions", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_UUID}/predictions", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_ID}/metadata", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_UUID}/metadata", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_ID}/footprints", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_UUID}/footprints", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_ID}/annotations", None),
    ("GET", f"/api/v1/images/{SEED_IMAGE_UUID}/annotations", None),
    ("PATCH", f"/api/v1/images/{SEED_IMAGE_ID}", None),
    ("PATCH", f"/api/v1/images/{SEED_IMAGE_UUID}", None),
    ("DELETE", f"/api/v1/images/{SEED_IMAGE_ID}", None),
    ("DELETE", f"/api/v1/images/{SEED_IMAGE_UUID}", None),
    ("DELETE", f"/api/v1/labels/{SEED_LABEL_ID}", None),
    ("DELETE", f"/api/v1/labels/{SEED_LABEL_UUID}", None),
    ("POST", "/api/v1/annotations/bulk-import", _BULK_IMPORT_PAYLOAD),
    ("PATCH", "/api/v1/users/set-active-organization", {"org_id": SEED_ORG_ID}),
    ("PATCH", "/api/v1/users/set-active-organization", {"org_id": SEED_ORG_UUID}),
]

# Endpoints protected by @roles_required("admin").
ROLES_REQUIRED_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/api/v1/images/presigned-put-url", None),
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

    @pytest.mark.parametrize("method, path", PROTECTED_ENDPOINTS)
    def test_unauthenticated_protected_endpoints(
        self, client: FlaskClient, method: str, path: str
    ) -> None:
        """Verify protected endpoints reject unauthenticated requests with 401.

        Args:
            client (FlaskClient): Unauthenticated test client fixture.
            method (str): HTTP method to issue.
            path (str): Target endpoint path.
        """
        payload = (
            _BULK_IMPORT_EMPTY_PAYLOAD
            if path == "/api/v1/annotations/bulk-import"
            else None
        )
        response = client.open(path, method=method, json=payload)
        assert response.status_code == 401, (
            f"{method} {path} returned {response.status_code}, expected 401"
        )

    @pytest.mark.parametrize("method, path, payload", SPICEDB_PERMISSION_ENDPOINTS)
    def test_spicedb_permission_denied(
        self,
        auth_client: FlaskClient,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
    ) -> None:
        """Verify SpiceDB-enforced endpoints return 401 when permission is denied.

        Args:
            auth_client (FlaskClient): Authenticated admin test client fixture.
            method (str): HTTP method to issue.
            path (str): Target endpoint path with seeded resource ID/UUID.
            payload (dict[str, Any] | None): Optional JSON body for the request.
        """
        spice_client = cast(MockSpiceClient, base._spice_client)
        with spice_client.denied():
            response = auth_client.open(path, method=method, json=payload)
        assert response.status_code == 401, (
            f"{method} {path} returned {response.status_code}, expected 401"
        )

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
        """Verify @roles_required('admin') endpoints return 403 for non-admins.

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
