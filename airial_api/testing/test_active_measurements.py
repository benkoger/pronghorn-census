"""Integration and unit tests for active measurements and predictions endpoints."""

# Pytest runner for the active measurement and prediction routers in the Airial API
# Author: Owen Martin
# ---------------------------------------------------------------------------------------------------------------------------
# Runs like test_images.py: against the sample database, every test inside a
# transaction that is rolled back, S3 mocked, the tester account logged in.
# The survey's own measurement rows are deleted inside that transaction first,
# so the tests see the survey as the sample database has it, without one.
# Cache keys written by the routes are dropped after each test.

import io
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, ClassVar, cast
from uuid import UUID, uuid4

import numpy as np
import pytest
from PIL import Image as PILImage
from psycopg.rows import tuple_row
from pydantic import TypeAdapter
from testing_core import APITester

from ais import Proposal, SurveyTerms
from ais.overlap import coverage_weights
from app import proposal_store
from app.extensions import base, cache
from crop_generator import cluster_windows
from database.errors import MeasurementBlocked
from database.modules import activemeasurement as am
from database.object_models.base import Keyring
from database.object_models.core.am_units import AmUnit
from database.object_models.core.images import (
    CreateImageReq,
    CreateReviewedAreaReq,
    Image,
    ReviewedArea,
)
from database.object_models.core.predictions import Prediction
from database.object_models.project_management.active_measurements import (
    ActiveMeasurement,
    CreateProposalReq,
)
from database.object_models.project_management.models import Model
from database.object_models.project_management.surveys import (
    CreateSurveyReq,
    Survey,
    SurveyStatus,
)
from testing.mock_spicedb import MockSpiceClient

AM = "/api/v1/active-measurements"

SURVEY = {"pkey": 1, "uuid": "f4c0b5e0-af30-46fa-a276-6169932b6a34"}
LABEL = {"pkey": 3, "uuid": "d36185ab-1ae4-42f9-86b8-ec2f98f67693"}  # pronghorn
MODEL = {"pkey": 2, "uuid": "f5f4caad-1fd4-46a7-982e-21d396a36d48"}
IMAGE_ID = 1047
IMAGE_UUID = "26be495e-3ec2-41c8-ba14-d0b65726bb67"
IMAGE_SIZE = (8256, 5504)  # the sample image's declared size: tiles are cut from it

CACHE_KEYS = (
    "am_state_{uuid}",
    "am_terms_{uuid}",
    "am_area_{uuid}",
    "am_threshold_{uuid}",
    "am_boxes_{uuid}",
)


def _ttl(key: str) -> int:
    """Seconds until the cache key expires: -1 without an expiry, -2 when missing."""
    backend = cache.cache
    return backend._read_client.ttl(f"{backend.key_prefix}{key}")


def _sql(statement: str, params: dict | None = None) -> None:
    def run(cursor, db):
        cursor.execute(statement, params or {})

    base.execute(run)


@lru_cache(maxsize=1)
def _sample_source_jpeg() -> bytes:
    """Encodes the sample 8256x5504 JPEG payload once per worker process."""
    buf = io.BytesIO()
    PILImage.new("RGB", IMAGE_SIZE, color="olive").save(buf, format="JPEG", quality=30)
    return buf.getvalue()


class MeasurementFixtures(APITester):
    """The survey without a measurement, then with one, its tiles and its first generation.

    Shared with the survey map's tests; pytest collects only the classes named Test*.
    """

    _SAMPLE_IMAGE_CACHE: ClassVar[dict[str, Any] | None] = None

    @pytest.fixture
    def bare_survey(self, auth_client):
        """The survey as the sample database ships it: no measurement."""
        _sql(
            "DELETE FROM projectmanagement.active_measurements "
            "WHERE survey_id = %(s)s;",
            {"s": SURVEY["pkey"]},
        )
        yield SURVEY

    @pytest.fixture
    def measurement(self, auth_client, bare_survey):
        """Creates an active measurement fixture for testing."""
        res = auth_client.post(
            AM,
            json={
                "survey_ids": SURVEY,
                "label_ids": LABEL,
                "random_seed": 7,
                "retraining_cadence": 0,
                "target_percentage": 0.1,
            },
        )
        assert res.status_code == 201
        row = res.get_json()
        yield row
        for key in CACHE_KEYS:
            cache.delete(key.format(uuid=row["uuid"]))

    @pytest.fixture
    def tiles(self, auth_client, measurement):
        """The eight tiles of the sample image, cut if the database lacks them."""
        res = auth_client.post(
            f"{AM}/tiles", json={"survey_id": SURVEY["uuid"], "image_ids": [IMAGE_ID]}
        )
        assert res.status_code == 201
        mine = [t for t in res.get_json() if t["image_id"] == IMAGE_ID]
        assert len(mine) == am.TILE_ROWS * am.TILE_COLS
        return mine

    @pytest.fixture
    def proposal(self, auth_client, measurement, tiles):
        """Generation 0 over the sample image's tiles, every unit equally likely."""
        ids = [t["reviewed_area_id"] for t in tiles]
        res = auth_client.post(
            f"{AM}/{measurement['uuid']}/proposals",
            json={
                "reviewed_area_ids": ids,
                "raw": [1.0] * len(ids),
                "proposal": [1.0] * len(ids),
                "n_labels": 0,
                "alpha": 0.5,
            },
        )
        assert res.status_code == 201
        return res.get_json()

    @pytest.fixture
    def source_image(self, auth_client):
        """The sample image's bytes in the mocked bucket, at its declared size."""
        if MeasurementFixtures._SAMPLE_IMAGE_CACHE is None:
            MeasurementFixtures._SAMPLE_IMAGE_CACHE = auth_client.get(
                f"/api/v1/images/{IMAGE_UUID}"
            ).get_json()
        img = dict(MeasurementFixtures._SAMPLE_IMAGE_CACHE)
        self.s3.put_object(
            Bucket=self.bucket_name, Key=img["img_key"], Body=_sample_source_jpeg()
        )
        return img


class TestActiveMeasurements(MeasurementFixtures):
    """Test suite for the active measurements API endpoints and state lifecycle."""

    # -------------------------------------------------------------------------
    # 1. Status and estimate before anything exists
    # -------------------------------------------------------------------------

    def test_status_without_measurement(self, auth_client, bare_survey):
        """Verify that survey status reflects absence of active measurement."""
        res = auth_client.get(f"{AM}/status", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 200
        status = res.get_json()
        assert status["measurement"] is None
        assert status["ready"] is False
        assert [s["key"] for s in status["steps"]] == [
            "detections", "footprints", "tiles", "measurement", "proposal", "terms"
        ]
        assert [s["key"] for s in status["steps"] if s["optional"]] == ["terms"]
        assert status["terms"] is None

    def test_estimate_not_prepared(self, auth_client, bare_survey):
        """Verify estimate response when survey is not prepared."""
        res = auth_client.get(f"{AM}/estimate", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 200
        est = res.get_json()
        assert est["status"] == "not prepared"
        assert est["active_measurement_id"] is None
        assert est["count"] is None

    def test_status_and_estimate_unknown_survey(self, auth_client):
        """Verify 404 responses for status and estimate on unknown survey UUID."""
        res = auth_client.get(f"{AM}/status", query_string={"survey_id": str(uuid4())})
        assert res.status_code == 404
        res = auth_client.get(f"{AM}/estimate", query_string={"survey_id": str(uuid4())})
        assert res.status_code == 404

    # -------------------------------------------------------------------------
    # 2. The measurement row
    # -------------------------------------------------------------------------

    def test_create_measurement_schema(self, measurement):
        """Validate response schema for a created active measurement."""
        ActiveMeasurement.Response.model_validate(measurement)
        assert measurement["survey_id"] == SURVEY["pkey"]
        assert measurement["label_id"] == LABEL["pkey"]
        assert measurement["final_count"] is None

    def test_create_measurement_invalid(self, auth_client, bare_survey):
        """Verify 400 response when creating measurement with invalid payload."""
        res = auth_client.post(AM, json={"survey_ids": SURVEY})
        assert res.status_code == 400

    def test_get_measurement(self, auth_client, measurement):
        """Verify retrieving an active measurement by UUID and integer ID."""
        res = auth_client.get(f"{AM}/{measurement['uuid']}")
        assert res.status_code == 200
        assert res.get_json()["uuid"] == measurement["uuid"]
        res = auth_client.get(f"{AM}/{measurement['active_measurement_id']}")
        assert res.status_code == 200

    def test_get_measurement_not_found(self, auth_client):
        """Verify 404 response when retrieving non-existent measurement."""
        res = auth_client.get(f"{AM}/{uuid4()}")
        assert res.status_code == 404

    def test_update_measurement(self, auth_client, measurement):
        """Verify updating measurement fields such as target percentage."""
        res = auth_client.patch(
            f"{AM}/{measurement['uuid']}", json={"target_percentage": 0.05}
        )
        assert res.status_code == 200
        assert res.get_json()["target_percentage"] == 0.05

    def test_delete_measurement(self, auth_client, measurement):
        """Verify deleting an active measurement and dropping its cached state."""
        res = auth_client.delete(f"{AM}/{measurement['uuid']}")
        assert res.status_code == 204
        assert auth_client.get(f"{AM}/{measurement['uuid']}").status_code == 404
        assert cache.get(f"am_state_{measurement['uuid']}") is None

    def test_status_with_measurement(self, auth_client, measurement):
        """Verify survey status reporting when an active measurement exists."""
        res = auth_client.get(f"{AM}/status", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 200
        status = res.get_json()
        assert status["measurement"]["uuid"] == measurement["uuid"]
        assert status["proposal_generations"] == 0

    def test_estimate_waiting_for_proposal(self, auth_client, measurement):
        """Verify estimate status while waiting for initial proposal generation."""
        res = auth_client.get(f"{AM}/estimate", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 200
        est = res.get_json()
        assert est["status"] == "waiting for proposal"
        assert est["uuid"] == measurement["uuid"]
        assert est["count"] is None

    def test_next_unit_before_proposal(self, auth_client, measurement):
        """Verify 409 conflict when requesting next unit before proposal exists."""
        res = auth_client.get(f"{AM}/next-unit", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 409

    def test_proposals_listed_empty_before_generation_zero(self, auth_client, measurement):
        """Verify empty proposal list before initial generation is created."""
        res = auth_client.get(f"{AM}/{measurement['uuid']}/proposals")
        assert res.status_code == 200
        assert res.get_json() == []

    # -------------------------------------------------------------------------
    # 3. Tiles
    # -------------------------------------------------------------------------

    def test_tiles_cut_once(self, auth_client, measurement, tiles):
        """A second cut of the same image adds nothing; the listing carries bounds."""
        res = auth_client.post(
            f"{AM}/tiles", json={"survey_id": SURVEY["uuid"], "image_ids": [IMAGE_ID]}
        )
        assert res.status_code == 201
        again = [t for t in res.get_json() if t["image_id"] == IMAGE_ID]
        assert {t["reviewed_area_id"] for t in again} == {
            t["reviewed_area_id"] for t in tiles
        }

        res = auth_client.get(f"{AM}/tiles", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 200
        listed = [t for t in res.get_json() if t["image_id"] == IMAGE_ID]
        assert len(listed) == len(tiles)
        for key in ("area_tx", "area_ty", "area_bx", "area_by", "name", "uuid"):
            assert key in listed[0]
        assert all(t["name"].endswith(f"__r{r}c{c}") for t, (r, c) in zip(
            sorted(listed, key=lambda t: (t["area_ty"], t["area_tx"])),
            [(r, c) for r in range(am.TILE_ROWS) for c in range(am.TILE_COLS)],
        ))

    # -------------------------------------------------------------------------
    # 4. Proposal generations as rows
    # -------------------------------------------------------------------------

    def test_proposal_rows(self, app, auth_client, measurement, tiles, proposal):
        """Verify stored proposal generations and their unit vectors."""
        assert proposal == {"generation": 0, "n_labels": 0}

        # the listing summarises the generations without their vectors
        res = auth_client.get(f"{AM}/{measurement['uuid']}/proposals")
        assert res.status_code == 200
        rows = res.get_json()
        assert rows == [
            {"generation": 0, "n_labels": 0, "n_units": len(tiles), "model_id": None, "alpha": 0.5}
        ]

        # the row itself holds the vectors, one entry per unit
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            stored = base.execute(am.get_proposals, row)
            assert len(stored) == 1
            assert len(stored[0].proposal) == len(tiles)
            assert sorted(stored[0].reviewed_area_ids) == sorted(
                t["reviewed_area_id"] for t in tiles
            )

        res = auth_client.get(f"{AM}/status", query_string={"survey_id": SURVEY["uuid"]})
        assert res.get_json()["proposal_generations"] == 1

    def test_proposal_duplicate_and_out_of_order(self, auth_client, measurement, tiles, proposal):
        """Verify rejection of duplicate or out-of-order proposal generations."""
        ids = [t["reviewed_area_id"] for t in tiles]
        body = {
            "reviewed_area_ids": ids,
            "raw": [1.0] * len(ids),
            "proposal": [1.0] * len(ids),
            "n_labels": 0,
            "alpha": 0.5,
        }
        # the same generation again: nothing stored
        res = auth_client.post(f"{AM}/{measurement['uuid']}/proposals", json=body)
        assert res.status_code == 409
        # a later generation must keep the unit order
        res = auth_client.post(
            f"{AM}/{measurement['uuid']}/proposals",
            json={**body, "reviewed_area_ids": list(reversed(ids)), "n_labels": 4},
        )
        assert res.status_code == 409
        rows = auth_client.get(f"{AM}/{measurement['uuid']}/proposals").get_json()
        assert len(rows) == 1

    def test_proposal_rejected_before_check(self, auth_client, measurement, tiles):
        """A payload the Proposal itself refuses is a 409 before any row is read."""
        ids = [t["reviewed_area_id"] for t in tiles]
        shapes = {
            "raw shorter than the units": {"raw": [1.0] * (len(ids) - 1), "proposal": [1.0] * len(ids)},
            "repeated unit": {"reviewed_area_ids": ids[:-1] + ids[:1]},
            "negative proposal": {"proposal": [-1.0] + [1.0] * (len(ids) - 1)},
        }
        for reason, override in shapes.items():
            body = {
                "reviewed_area_ids": ids,
                "raw": [1.0] * len(ids),
                "proposal": [1.0] * len(ids),
                "n_labels": 0,
                "alpha": 0.5,
                **override,
            }
            res = auth_client.post(f"{AM}/{measurement['uuid']}/proposals", json=body)
            assert res.status_code == 409, reason

        assert auth_client.get(f"{AM}/{measurement['uuid']}/proposals").get_json() == []

    def test_proposal_next_generation(self, auth_client, measurement, tiles, proposal):
        """Verify posting subsequent proposal generations."""
        ids = [t["reviewed_area_id"] for t in tiles]
        res = auth_client.post(
            f"{AM}/{measurement['uuid']}/proposals",
            json={
                "reviewed_area_ids": ids,
                "raw": [1.0] * len(ids),
                "proposal": [2.0] * len(ids),
                "n_labels": 4,
                "alpha": 0.5,
            },
        )
        assert res.status_code == 201
        assert res.get_json()["generation"] == 1
        rows = auth_client.get(f"{AM}/{measurement['uuid']}/proposals").get_json()
        assert [r["generation"] for r in rows] == [0, 1]

    def test_proposal_denies_unauthorized_reviewed_area(
        self, auth_client, measurement, tiles
    ):
        """Verify SpiceDB denial on any reviewed_area_id rejects the proposal with 401."""
        ids = [t["reviewed_area_id"] for t in tiles]
        spice_client = cast(MockSpiceClient, base._spice_client)
        with spice_client.denied_for(resource_ids=[tiles[0]["uuid"]]):
            res = auth_client.post(
                f"{AM}/{measurement['uuid']}/proposals",
                json={
                    "reviewed_area_ids": ids,
                    "raw": [1.0] * len(ids),
                    "proposal": [1.0] * len(ids),
                    "n_labels": 0,
                    "alpha": 0.5,
                },
            )
        assert res.status_code == 401
        assert auth_client.get(f"{AM}/{measurement['uuid']}/proposals").get_json() == []

    def test_proposal_rejects_foreign_survey_reviewed_area(
        self, app, auth_client, measurement, tiles
    ):
        """Verify reviewed_area_ids from another survey are rejected with 409."""
        with app.app_context():
            foreign_survey = base.insert(
                Survey,
                CreateSurveyReq(
                    project_ids=Keyring(
                        1, UUID("58bb015b-cc74-45a2-b986-def9173cdf86")
                    ),
                    herd_unit_ids=Keyring(
                        1, UUID("4317a307-9595-4116-be11-c7584561dd8d")
                    ),
                    survey_date=datetime(2024, 6, 27, 18, 0, tzinfo=UTC),
                    name="foreign-survey",
                    status=SurveyStatus.UPLOADED,
                ),
            )
            foreign_image = base.insert(
                Image,
                CreateImageReq(
                    name="foreign-image.jpg",
                    herd_unit_ids=Keyring(
                        1, UUID("4317a307-9595-4116-be11-c7584561dd8d")
                    ),
                    survey_ids=Keyring(foreign_survey.survey_id, foreign_survey.uuid),
                    img_key="foreign/image.jpg",
                    image_length_px=100,
                    image_width_px=100,
                ),
            )
            foreign_ra = base.insert(
                ReviewedArea,
                CreateReviewedAreaReq(
                    image_ids=Keyring(foreign_image.image_id, foreign_image.uuid),
                    name="foreign-tile",
                    area_tx=0,
                    area_ty=0,
                    area_bx=10,
                    area_by=10,
                    reviewed_area_length_px=10,
                    reviewed_area_width_px=10,
                    ra_key="foreign/tile.jpg",
                ),
            )

        ids = [t["reviewed_area_id"] for t in tiles[:-1]] + [
            foreign_ra.reviewed_area_id
        ]
        res = auth_client.post(
            f"{AM}/{measurement['uuid']}/proposals",
            json={
                "reviewed_area_ids": ids,
                "raw": [1.0] * len(ids),
                "proposal": [1.0] * len(ids),
                "n_labels": 0,
                "alpha": 0.5,
            },
        )
        assert res.status_code == 409
        assert auth_client.get(f"{AM}/{measurement['uuid']}/proposals").get_json() == []

    # -------------------------------------------------------------------------
    # 5. Serving, review and the estimate
    # -------------------------------------------------------------------------

    def test_next_unit_without_source_image(self, auth_client, measurement, tiles, proposal):
        """A tile whose source image is not in the bucket is withheld, not skipped."""
        res = auth_client.get(f"{AM}/next-unit", query_string={"survey_id": SURVEY["uuid"]})
        assert res.status_code == 409
        assert "not in the bucket" in res.get_json()["message"]

    def test_serving_loop(self, auth_client, measurement, tiles, proposal, source_image):
        """Verify unit serving loop, draft annotations, and estimate progression."""
        survey = {"survey_id": SURVEY["uuid"]}
        tile_ids = {t["reviewed_area_id"] for t in tiles}

        first = auth_client.get(f"{AM}/next-unit", query_string=survey)
        assert first.status_code == 200
        unit = first.get_json()
        ReviewedArea.Response.model_validate(unit)
        assert unit["reviewed_area_id"] in tile_ids
        # drafted at the generation's threshold: a detector score
        assert 0 < unit["draft_threshold"] <= 1
        assert unit["n_boxes"] >= 0
        # the regressor's count of the unit, which the proposal posted as 1
        assert unit["expected_count"] == 1.0

        # the same unit until it is reviewed, and its crop is in the bucket now
        again = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert again["reviewed_area_id"] == unit["reviewed_area_id"]
        self.s3.head_object(Bucket=self.bucket_name, Key=unit["ra_key"])

        # the detector's boxes are drafted on it
        drafts = auth_client.get(f"/api/v1/reviewed-area/{unit['uuid']}/annotations").get_json()
        assert len(drafts) == unit["n_boxes"]

        res = auth_client.patch(f"/api/v1/reviewed-area/{unit['uuid']}/set-reviewed")
        assert res.status_code == 200

        second = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert second["reviewed_area_id"] != unit["reviewed_area_id"]

        res = auth_client.get(f"{AM}/{measurement['uuid']}/am-units")
        assert res.status_code == 200
        units = res.get_json()
        TypeAdapter(list[AmUnit.Response]).validate_python(units)
        assert len(units) == 2

        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["status"] == "measuring"
        assert est["n_reviewed"] == 1
        assert est["n_pending"] == 1
        assert est["n_units"] == len(tiles)
        assert est["phase"] == "full review"
        assert est["figures_from"] >= 100
        assert est["show_fraction"] == am.SHOW_FRACTION

    def test_upcoming_unit(self, auth_client, measurement, tiles, proposal, source_image):
        """The upcoming unit's crop is cut ahead, without the unit being served."""
        survey = {"survey_id": SURVEY["uuid"]}
        am_units = f"{AM}/{measurement['uuid']}/am-units"
        unit = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()

        res = auth_client.get(f"{AM}/upcoming-unit", query_string=survey)
        assert res.status_code == 200
        upcoming = res.get_json()
        ReviewedArea.Response.model_validate(upcoming)
        assert upcoming["reviewed_area_id"] != unit["reviewed_area_id"]
        self.s3.head_object(Bucket=self.bucket_name, Key=upcoming["ra_key"])

        # nothing is recorded or drafted, and the unit on screen is still the one served
        assert len(auth_client.get(am_units).get_json()) == 1
        drafts = auth_client.get(f"/api/v1/reviewed-area/{upcoming['uuid']}/annotations")
        assert not drafts.get_json()
        again = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert again["reviewed_area_id"] == unit["reviewed_area_id"]

        # once that is reviewed, the prepared unit is served, drafted as usual
        auth_client.patch(f"/api/v1/reviewed-area/{unit['uuid']}/set-reviewed")
        served = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert served["reviewed_area_id"] == upcoming["reviewed_area_id"]
        drafts = auth_client.get(f"/api/v1/reviewed-area/{served['uuid']}/annotations")
        assert len(drafts.get_json() or []) == served["n_boxes"]

    def test_upcoming_unit_before_proposal(self, auth_client, measurement):
        """No unit is known before a proposal is posted."""
        res = auth_client.get(
            f"{AM}/upcoming-unit", query_string={"survey_id": SURVEY["uuid"]}
        )
        assert res.status_code == 204

    def test_estimate_area_from_terms(
        self, app, auth_client, measurement, tiles, proposal, source_image
    ):
        """With the survey terms stored, the density is over their surveyed area."""
        survey = {"survey_id": SURVEY["uuid"]}
        unit = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        res = auth_client.patch(f"/api/v1/reviewed-area/{unit['uuid']}/set-reviewed")
        assert res.status_code == 200

        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            proposal_store.save_terms(
                row, SurveyTerms(habitable_area_m2=5.0e6, surveyed_area_m2=2.0e6)
            )

        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["n_reviewed"] == 1
        assert est["area_m2"] == 2.0e6
        if est["count"] is not None:
            assert est["density_per_km2"] == pytest.approx(est["count"] / 2.0)

    def test_terms_rebuilt_from_row(self, app, measurement):
        """The terms are stored on the measurement row and rebuilt from it when the cache is dropped."""
        terms = SurveyTerms(
            habitable_area_m2=5.0e6,
            surveyed_area_m2=2.0e6,
            transects=["0", "1"],
            transect_areas_m2=[1.5e6, 0.5e6],
        )
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            assert proposal_store.load_terms(row) is None
            proposal_store.save_terms(row, terms)

            cache.delete(f"am_terms_{row.uuid}")
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            assert row.terms == terms.as_dict()
            assert proposal_store.load_terms(row).as_dict() == terms.as_dict()
            assert cache.get(f"am_terms_{row.uuid}") is not None

    def test_review_to_exhaustion(self, auth_client, measurement, tiles, proposal, source_image):
        """Every unit served and reviewed: the measurement finishes with a count."""
        survey = {"survey_id": SURVEY["uuid"]}
        served = []
        while True:
            res = auth_client.get(f"{AM}/next-unit", query_string=survey)
            if res.status_code == 204:
                break
            assert res.status_code == 200
            unit = res.get_json()
            served.append(unit["reviewed_area_id"])
            assert auth_client.patch(
                f"/api/v1/reviewed-area/{unit['uuid']}/set-reviewed"
            ).status_code == 200

        assert len(served) == len(set(served))
        assert len(served) == len(tiles) - am.LAST_UNITS
        # a finished measurement's keys stay for the estimate, and expire
        assert 0 < _ttl(f"am_state_{measurement['uuid']}") <= proposal_store.FINISHED_TTL

        row = auth_client.get(f"{AM}/{measurement['uuid']}").get_json()
        assert row["final_count"] is not None

        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["status"] == "finished"
        assert est["n_reviewed"] == len(served)
        assert est["count"] == pytest.approx(row["final_count"])

        # no tiles are left to review, so it cannot be resumed
        assert est["can_resume"] is False
        assert auth_client.post(f"{AM}/{measurement['uuid']}/resume").status_code == 409

    def _review(self, auth_client, n):
        """Serves and reviews n units; returns them as served."""
        survey = {"survey_id": SURVEY["uuid"]}
        reviewed = []
        for _ in range(n):
            unit = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
            reviewed.append(unit)
            res = auth_client.patch(f"/api/v1/reviewed-area/{unit['uuid']}/set-reviewed")
            assert res.status_code == 200
        return reviewed

    def _add_animal(self, auth_client, unit):
        """Draws one more animal at the centre of a served unit."""
        corners = unit["dimensions"]
        x = (corners["top_left"]["x"] + corners["bottom_right"]["x"]) // 2
        y = (corners["top_left"]["y"] + corners["bottom_right"]["y"]) // 2
        res = auth_client.post(
            "/api/v1/annotations",
            json={
                "label_id": LABEL["pkey"],
                "image_ids": {"pkey": IMAGE_ID, "uuid": IMAGE_UUID},
                "herd_unit_id": 1,
                "box_tx": x - 10,
                "box_ty": y - 10,
                "box_bx": x + 10,
                "box_by": y + 10,
                "uuid": str(uuid4()),
                "type": "active measurement",
                "reviewed_area_ids": {"pkey": unit["reviewed_area_id"], "uuid": unit["uuid"]},
            },
        )
        assert res.status_code == 201

    def test_finish_and_resume(
        self, app, auth_client, measurement, tiles, proposal, source_image
    ):
        """The reviewer finishes; resuming continues in the same order with the same estimate."""
        survey = {"survey_id": SURVEY["uuid"]}
        uuid = measurement["uuid"]
        am_units = f"{AM}/{uuid}/am-units"
        reviewed = self._review(auth_client, 3)
        served = [unit["reviewed_area_id"] for unit in reviewed]
        pending = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()

        # an earlier tile is corrected: one more animal on the first
        self._add_animal(auth_client, reviewed[0])

        before = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert before["status"] == "measuring"
        # under review the keys do not expire
        assert _ttl(f"am_state_{uuid}") == -1
        assert before["stop_recommended_at"] is None
        assert before["can_resume"] is False
        assert before["count"] > 0
        pending_row = next(u for u in auth_client.get(am_units).get_json()
                           if u["reviewed_area_id"] == pending["reviewed_area_id"])

        res = auth_client.post(f"{AM}/{uuid}/finish")
        assert res.status_code == 200
        row = res.get_json()
        assert row["final_count"] == pytest.approx(before["count"])
        assert 0 < _ttl(f"am_state_{uuid}") <= proposal_store.FINISHED_TTL
        assert auth_client.get(f"{AM}/next-unit", query_string=survey).status_code == 204
        assert auth_client.get(f"{AM}/upcoming-unit", query_string=survey).status_code == 204

        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["status"] == "finished"
        assert est["can_resume"] is True
        assert est["count"] == pytest.approx(before["count"])

        # every reviewed unit holds its count and the running estimate a replay of the
        # corrected log gives at its step; the unit on screen is left as it was served
        with app.app_context():
            m = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            state = proposal_store.load(m)
            replayed = am._estimator(
                m, state, lambda: proposal_store.vectors(m, state),
                base.execute(am.get_unit_states, m),
            ).log()
        expected = {int(r.unit_id): r for r in replayed}
        assert sorted(expected) == sorted(served)

        closed = {u["reviewed_area_id"]: u for u in auth_client.get(am_units).get_json()}
        assert closed[served[0]]["human_count"] == reviewed[0]["n_boxes"] + 1
        for rid, r in expected.items():
            unit = closed[rid]
            assert unit["human_count"] == int(r.human_count)
            assert unit["current_count"] == pytest.approx(r.count)
            assert unit["current_ci_lower"] == pytest.approx(r.count - r.ci95_half)
            assert unit["current_ci_upper"] == pytest.approx(r.count + r.ci95_half)
        assert closed[served[-1]]["current_count"] == pytest.approx(before["count"])
        assert closed[pending["reviewed_area_id"]] == pending_row
        assert auth_client.post(f"{AM}/{uuid}/finish").status_code == 409

        res = auth_client.post(f"{AM}/{uuid}/resume")
        assert res.status_code == 200
        assert res.get_json()["final_count"] is None
        assert auth_client.post(f"{AM}/{uuid}/resume").status_code == 409
        # resuming lifts the expiry
        assert _ttl(f"am_state_{uuid}") == -1

        # resuming keeps what finishing wrote
        after = {u["reviewed_area_id"]: u for u in auth_client.get(am_units).get_json()}
        assert after == closed

        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["status"] == "measuring"
        assert est["count"] == pytest.approx(before["count"])

        # the pending unit is served first, then the serving order carries on
        again = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert again["reviewed_area_id"] == pending["reviewed_area_id"]
        auth_client.patch(f"/api/v1/reviewed-area/{again['uuid']}/set-reviewed")
        nxt = auth_client.get(f"{AM}/next-unit", query_string=survey).get_json()
        assert nxt["reviewed_area_id"] not in served + [pending["reviewed_area_id"]]

    def test_finish_refused(self, auth_client, measurement, tiles, proposal):
        """Nothing to finish before a tile is reviewed; nothing to resume before finishing."""
        uuid = measurement["uuid"]
        assert auth_client.post(f"{AM}/{uuid}/finish").status_code == 409
        assert auth_client.post(f"{AM}/{uuid}/resume").status_code == 409

    def test_finished_keys_expire(self, auth_client, measurement, tiles, proposal, source_image):
        """A finished measurement's cache keys expire, also when rebuilt; resuming lifts the expiry."""
        uuid = measurement["uuid"]
        survey = {"survey_id": SURVEY["uuid"]}
        keys = [key.format(uuid=uuid) for key in CACHE_KEYS]

        self._review(auth_client, 2)
        assert auth_client.get(f"{AM}/estimate", query_string=survey).status_code == 200
        cached = [key for key in keys if cache.get(key) is not None]
        assert f"am_state_{uuid}" in cached and f"am_threshold_{uuid}" in cached
        assert all(_ttl(key) == -1 for key in cached)

        assert auth_client.post(f"{AM}/{uuid}/finish").status_code == 200
        for key in cached:
            assert 0 < _ttl(key) <= proposal_store.FINISHED_TTL
        # nothing is written for the keys that were not there
        assert all(_ttl(key) == -2 for key in keys if key not in cached)

        # a key gone while finished is rebuilt by the estimate, with the expiry
        cache.delete(f"am_state_{uuid}")
        est = auth_client.get(f"{AM}/estimate", query_string=survey).get_json()
        assert est["status"] == "finished"
        assert 0 < _ttl(f"am_state_{uuid}") <= proposal_store.FINISHED_TTL

        assert auth_client.post(f"{AM}/{uuid}/resume").status_code == 200
        assert all(_ttl(key) == -1 for key in keys if cache.get(key) is not None)
        assert _ttl(f"am_state_{uuid}") == -1

    def test_stop_recommended_at(self, app, measurement):
        """The step the stop rule is first met at, read from the review log."""
        from ais import LogRow

        class Log:
            n_units = 1000

            def __init__(self, rel):
                self.rows = [
                    LogRow(step, str(step), 0, 0.0, 0.0, 100.0, 100.0 * rel(step))
                    for step in range(1, 401)
                ]

            def log(self):
                return self.rows

        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            # within the 10% target from the first check at 100; met PERSISTENCE later
            assert am.stop_recommended_at(row, Log(lambda s: 0.05)) == 100 + am.PERSISTENCE
            # outside it at 150, so the window starts again at 200
            assert am.stop_recommended_at(
                row, Log(lambda s: 0.2 if s == 150 else 0.05)
            ) == 200 + am.PERSISTENCE
            assert am.stop_recommended_at(row, Log(lambda s: 0.2)) is None

    def test_stop_expected_at(self, app, measurement):
        """The step the stop rule would be met at if the interval stays within target."""
        from ais import LogRow

        class Log:
            n_units = 1000

            def __init__(self, rel, last):
                self.rows = [
                    LogRow(step, str(step), 0, 0.0, 0.0, 100.0, 100.0 * rel(step))
                    for step in range(1, last + 1)
                ]

            def log(self):
                return self.rows

        def within(step):
            return 0.05

        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            # within since the check at 100: met PERSISTENCE after it
            assert am.stop_expected_at(row, Log(within, 120)) == 100 + am.PERSISTENCE
            # within only since after the check at 100: the run opens at the next check
            assert am.stop_expected_at(
                row, Log(lambda s: 0.2 if s <= 110 else 0.05, 120)
            ) == 150 + am.PERSISTENCE
            # before the minimum sample: the run opens at its first check
            assert am.stop_expected_at(row, Log(within, 30)) == 100 + am.PERSISTENCE
            # outside the target now, or the rule already met: nothing expected
            assert am.stop_expected_at(row, Log(lambda s: 0.2, 120)) is None
            assert am.stop_expected_at(row, Log(within, 160)) is None

    # -------------------------------------------------------------------------
    # 6. The proposal store: cache in front of the rows
    # -------------------------------------------------------------------------

    def test_state_rebuilt_from_rows(self, app, auth_client, measurement, tiles, proposal):
        """Verify serving state rebuilding from stored rows when cache is cleared."""
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            key = f"am_state_{row.uuid}"
            cache.delete(key)
            state = proposal_store.load(row)
            assert state is not None
            assert cache.get(key) is not None
            assert sorted(state.reviewed_area_ids) == sorted(
                t["reviewed_area_id"] for t in tiles
            )
            assert len(state.order) == len(tiles)

            cached = proposal_store.load(row)
            assert cached.order == state.order

            proposal_store.release(row)
            assert cache.get(key) is None

    def test_threshold_cached_per_generation(
        self, app, auth_client, measurement, tiles, proposal
    ):
        """The draft threshold is computed once and dropped when a generation lands."""
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            state = proposal_store.load(row)
            key = f"am_threshold_{row.uuid}"
            cache.delete(key)
            threshold = proposal_store.load_threshold(row, state)
            assert 0 < threshold <= 1
            assert cache.get(key) is not None
            assert proposal_store.load_threshold(row, state) == threshold

            ids = state.reviewed_area_ids
            proposal_store.save(
                row,
                Proposal(
                    generation=1,
                    n_labels=1,
                    reviewed_area_ids=ids,
                    raw=np.full(len(ids), 100.0),
                    proposal=np.ones(len(ids)),
                ),
            )
            assert cache.get(key) is None
            # a far larger expected total admits more boxes: a lower score
            assert proposal_store.load_threshold(row, proposal_store.load(row)) <= threshold

    def test_area_cached_once(self, app, auth_client, measurement, tiles, proposal):
        """Verify surveyed area calculation caching in proposal store."""
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            state = proposal_store.load(row)
            key = f"am_area_{row.uuid}"
            cache.delete(key)
            area = proposal_store.load_area(row, state)
            assert area is None or area > 0
            if area is not None:
                assert cache.get(key) is not None
                assert proposal_store.load_area(row, state) == area

    # -------------------------------------------------------------------------
    # 7. Module functions behind the routes
    # -------------------------------------------------------------------------

    def test_draft_threshold(self, app, auth_client, measurement, tiles):
        """The k-th highest detector score of the label on the tiled images."""
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])

            def scores(cursor, db):
                detector = am.get_detection_model(cursor, db, row.survey_id)
                cursor.row_factory = tuple_row
                cursor.execute(
                    """
                    SELECT p.score
                    FROM core.predictions p
                    JOIN projectmanagement.labels l ON l.label = p.label
                    WHERE p.model_id = %(m)s AND l.label_id = %(l)s
                      AND p.image_id IN (
                          SELECT ra.image_id FROM core.reviewed_area ra
                          JOIN core.images i ON i.image_id = ra.image_id
                          WHERE i.survey_id = %(s)s AND ra.type = 'active measurement')
                    ORDER BY p.score DESC;
                    """,
                    {"m": detector.model_id, "l": row.label_id, "s": row.survey_id},
                )
                return [float(r[0]) for r in cursor.fetchall()]

            ranked = base.execute(scores)
            assert ranked, "the sample survey has detector boxes on its tiled images"

            assert base.execute(am.draft_threshold, row, 0.0) == am.NO_DRAFTS
            assert base.execute(am.draft_threshold, row, 0.4) == am.NO_DRAFTS
            assert base.execute(am.draft_threshold, row, 1.0) == ranked[0]
            k = min(5, len(ranked))
            assert base.execute(am.draft_threshold, row, float(k)) == ranked[k - 1]
            # more animals expected than boxes: every box is drafted
            assert base.execute(am.draft_threshold, row, len(ranked) + 10.0) == ranked[-1]

    def test_count_unit_boxes(self, app, auth_client, measurement, tiles):
        """Verify the detector's boxes are counted across the sample image's tiles."""
        threshold = 0.5
        preds = auth_client.get(f"/api/v1/images/{IMAGE_UUID}/predictions").get_json()
        above = [p for p in preds if p["score"] >= threshold]
        with app.app_context():
            row = base.get(ActiveMeasurement, measurement["active_measurement_id"])
            total_boxes = 0
            for tile in tiles:
                total_boxes += base.execute(
                    am.count_unit_boxes, row, tile["reviewed_area_id"], threshold
                )
        # the tiles partition the image, so their boxes are the image's boxes of the label
        assert total_boxes <= len(above)

    def test_empty_estimate_shape(self, app):
        """Verify structure and default values of empty survey estimate."""
        with app.app_context():
            est = am.empty_estimate(SURVEY["pkey"])
            assert est["status"] == "not prepared"
            assert est["show_fraction"] == am.SHOW_FRACTION
            for key in ("count", "ci_lower", "ci_upper", "phase", "figures_from"):
                assert est[key] is None

class TestActiveMeasurementUnits:
    """Pure unit tests for active measurement helpers without DB/Flask fixtures."""

    def test_preparation_steps(self):
        """Verify preparation steps parsing and completion status logic."""
        steps = am.preparation_steps(
            {
                "images": 2,
                "images_with_predictions": 1,
                "detector": {"name": "det", "uuid": "u", "boxes": 7, "images": 1},
                "images_with_footprints": 0,
                "tiles": 0,
                "georeferenced_images_without_tiles": 0,
                "measurement": None,
                "proposal_generations": 0,
            }
        )
        done = {s["key"]: s["done"] for s in steps}
        assert steps[0]["detail"] == "det"
        assert done == {
            "detections": True,
            "footprints": False,
            "tiles": False,
            "measurement": False,
            "proposal": False,
            "terms": False,
        }

        # The terms step reports the habitable area and the transects.
        terms = {"habitable_area_m2": 2.5e9, "transects": 12}
        steps = am.preparation_steps(
            {"images_with_predictions": 0, "images_with_footprints": 0, "tiles": 0,
             "georeferenced_images_without_tiles": 0, "measurement": None,
             "proposal_generations": 0, "terms": terms}
        )
        assert steps[-1]["done"] is True
        assert steps[-1]["detail"] == "habitable area 2,500 km², 12 transects"

    def test_coverage_weights(self):
        """Verify an animal weighs 1 / (1 + the other images covering it)."""
        assert coverage_weights([]).size == 0
        assert coverage_weights([0, 1, 3]).tolist() == [1.0, 0.5, 0.25]

    def test_cluster_windows(self):
        """Verify the windows cover every box and stay inside the image."""
        assert cluster_windows([], 1000, 1000, 100) == []

        # Two animals close together: one window around both.
        near = [[100, 100, 120, 120], [150, 150, 170, 170]]
        assert cluster_windows(near, 1000, 1000, 100) == [(85, 85, 185, 185)]

        # Far apart: a window each, kept inside the image.
        far = [[0, 0, 20, 20], [950, 950, 990, 990]]
        windows = sorted(cluster_windows(far, 1000, 1000, 100))
        assert windows == [(0, 0, 100, 100), (900, 900, 1000, 1000)]

        # A box larger than a window: a window at each box's center.
        assert cluster_windows([[0, 0, 300, 300]], 1000, 1000, 100) == [
            (100, 100, 200, 200)
        ]

    def test_create_proposal_req_auth_targets(self):
        """Verify CreateProposalReq declares reviewed_area_ids and optional model_id."""
        req = CreateProposalReq(
            reviewed_area_ids=[10, 20],
            raw=[1.0, 2.0],
            proposal=[1.0, 2.0],
        )
        assert req.auth_targets() == [(ReviewedArea, [10, 20])]

        req_with_model = CreateProposalReq(
            reviewed_area_ids=[10],
            raw=[1.0],
            proposal=[1.0],
            model_id=5,
        )
        assert req_with_model.auth_targets() == [(ReviewedArea, [10]), (Model, 5)]

        empty_req = CreateProposalReq(reviewed_area_ids=[], raw=[], proposal=[])
        assert empty_req.auth_targets() == []

    def test_create_generation_rejects_foreign_survey_units(self, monkeypatch):
        """Verify create_generation raises MeasurementBlocked for foreign reviewed_area_ids."""
        monkeypatch.setattr(am, "get_proposals", lambda cursor, db, m: [])

        class _FakeCursor:
            row_factory = None

            def execute(self, stmt, params):
                self.params = params

            def fetchall(self):
                return [(10,)]

        class _FakeDb:
            def _insert(self, *args, **kwargs):
                raise AssertionError("_insert must not be called for foreign units")

        measurement = ActiveMeasurement(
            active_measurement_id=1,
            survey_id=42,
            label_id=3,
            random_seed=7,
            retraining_cadence=0,
            created=datetime(2024, 6, 27, 18, 0, tzinfo=UTC),
            modified=datetime(2024, 6, 27, 18, 0, tzinfo=UTC),
            uuid=UUID("00000000-0000-4000-8000-000000000001"),
        )
        proposal = Proposal(
            generation=0,
            n_labels=0,
            reviewed_area_ids=[10, 99],
            raw=np.array([1.0, 1.0]),
            proposal=np.array([1.0, 1.0]),
        )

        with pytest.raises(MeasurementBlocked, match="99"):
            am.create_generation(
                cast(Any, _FakeCursor()),
                cast(Any, _FakeDb()),
                measurement,
                proposal,
            )


class TestPredictions(APITester):
    """Test suite for the predictions REST endpoints."""

    def _one(self, auth_client) -> dict:
        preds = auth_client.get(f"/api/v1/images/{IMAGE_UUID}/predictions").get_json()
        assert preds
        return preds[0]

    def test_get_predictions_bulk(self, auth_client):
        """Verify retrieving predictions in bulk by object ID query."""
        pred = self._one(auth_client)
        res = auth_client.get("/api/v1/predictions", query_string={"object_ids": pred["uuid"]})
        assert res.status_code == 200
        rows = res.get_json()
        TypeAdapter(list[Prediction.Response]).validate_python(rows)
        assert rows[0]["uuid"] == pred["uuid"]

    def test_get_prediction_by_id(self, auth_client):
        """Verify retrieving single prediction by UUID and handling 404s."""
        pred = self._one(auth_client)
        res = auth_client.get(f"/api/v1/predictions/{pred['uuid']}")
        assert res.status_code == 200
        Prediction.Response.model_validate(res.get_json())
        assert auth_client.get(f"/api/v1/predictions/{uuid4()}").status_code == 404

    def test_create_prediction(self, auth_client):
        """Verify creating a prediction record with coordinates and score."""
        res = auth_client.post(
            "/api/v1/predictions",
            json={
                "image_ids": {"pkey": IMAGE_ID, "uuid": IMAGE_UUID},
                "model_ids": MODEL,
                "label": 2,
                "score": 0.42,
                "box_tx": 10,
                "box_ty": 10,
                "box_bx": 40,
                "box_by": 40,
            },
        )
        assert res.status_code == 200
        created = Prediction.Response.model_validate(res.get_json())
        assert created.score == 0.42
        assert created.label == 2
        assert created.dimensions == {
            "top_left": {"x": 10, "y": 10},
            "bottom_right": {"x": 40, "y": 40},
        }
        assert auth_client.get(f"/api/v1/predictions/{created.uuid}").status_code == 200

    def test_create_prediction_invalid(self, auth_client):
        """Verify 400 response when creating a prediction with missing fields."""
        res = auth_client.post("/api/v1/predictions", json={"score": 0.5})
        assert res.status_code == 400
