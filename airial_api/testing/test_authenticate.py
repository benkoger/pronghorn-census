"""Integration and unit tests for the Authentication API endpoints."""

import re
from collections.abc import Generator, Iterator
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
SEED_SURVEY_ID = 1
SEED_SURVEY_UUID = "f4c0b5e0-af30-46fa-a276-6169932b6a34"
SEED_MODEL_ID = 2
SEED_MODEL_UUID = "f5f4caad-1fd4-46a7-982e-21d396a36d48"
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


# Endpoints where SpiceDB authorization decorators resolve resource identifiers and query SpiceDB.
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
    ("GET", f"/api/v1/surveys/{SEED_SURVEY_ID}", None),
    ("GET", f"/api/v1/surveys/{SEED_SURVEY_UUID}", None),
    ("GET", f"/api/v1/active-measurements/estimate?survey_id={SEED_SURVEY_UUID}", None),
    (
        "POST",
        "/api/v1/active-measurements",
        {
            "survey_ids": {"pkey": SEED_SURVEY_ID, "uuid": SEED_SURVEY_UUID},
            "label_ids": {"pkey": SEED_LABEL_ID, "uuid": SEED_LABEL_UUID},
            "random_seed": 7,
        },
    ),
    ("GET", f"/api/v1/models/{SEED_MODEL_ID}", None),
    ("GET", f"/api/v1/models/{SEED_MODEL_UUID}", None),
    ("GET", f"/api/v1/reviewed-area/{SEED_REVIEWED_AREA_UUID}", None),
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
