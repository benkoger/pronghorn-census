"""Endpoints for managing active measurements in the API."""

from typing import cast
from uuid import UUID

from flask import Blueprint
from flask_login import current_user, login_required
from flask_pydantic import validate

from ais import MeasurementState, Proposal
from app import proposal_store, tile_crops
from app.decorators import (
    body_permission_required,
    path_permission_required,
    query_permission_required,
)
from app.extensions import base
from database.errors import MeasurementBlocked, ObjectNotFound
from database.modules import abundance, activemeasurement
from database.object_models.base import Keyring
from database.object_models.core.am_units import AmUnit
from database.object_models.core.images import ReviewedArea
from database.object_models.project_management.active_measurements import (
    ActiveMeasurement,
    ActiveMeasurementQuery,
    CreateActiveMeasurement,
    CreateProposalReq,
    CreateTermsReq,
    CreateTilesReq,
    UpdateActiveMeasurement,
)
from database.object_models.project_management.surveys import Survey
from database.object_models.user_management import User

activeMeasBp = Blueprint(
    "active_measurements", __name__, url_prefix="/api/v1/active-measurements"
)


# ---------------------------------------------------------------------------------------------------------------------------
# GET


@activeMeasBp.get("/next-unit")
@login_required
@validate()
@query_permission_required("access")
def get_next_unit(query: ActiveMeasurementQuery):
    """Retrieve the next reviewed area to annotate for a survey's measurement.

    ---
    parameters:
      - name: survey_id
        in: query
        required: true
        type: string
        format: uuid
        description: Survey whose active measurement is being reviewed.
    responses:
      200:
        description: >
          The reviewed area to annotate next, with the regressor's expected
          count of it, the number of the detector's boxes at or above the
          draft threshold and the threshold. Repeats until it is marked
          reviewed.
      204:
        description: The active measurement is finished.
      401:
        description: Unauthorized.
      404:
        description: Survey or active measurement not found.
      409:
        description: No proposal posted yet, or a proposal refit is pending.
      500:
        description: Database error.
    """
    survey = base.get(Survey, query.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    measurement = base.execute(activemeasurement.get_recent_measurement, survey_ids)
    state = proposal_store.load(measurement)
    # The score boxes are drafted at: where the detector's box count over the
    # units meets the regressor's expected total. Nothing is drafted without
    # a proposal, which next_unit refuses anyway.
    threshold = (
        proposal_store.load_threshold(measurement, state)
        if state is not None
        else activemeasurement.NO_DRAFTS
    )

    reviewed_area_ids = base.execute(
        activemeasurement.next_unit,
        measurement,
        state,
        cast(User, current_user),
        lambda: proposal_store.vectors(measurement, cast(MeasurementState, state)),
        threshold,
    )

    if reviewed_area_ids is None:
        # The tiles ran out on this request: the measurement has just finished
        if measurement.final_count is None:
            proposal_store.retire(measurement)
        return "", 204

    reviewed_area = base.get(ReviewedArea, reviewed_area_ids.pkey)
    tile_crops.ensure_crop(reviewed_area)

    # With the regressor's expected count of the unit, from the generation
    # whose counts set the draft threshold, and the number of the detector's
    # boxes at or above it, for the reviewer.
    expected = cast(MeasurementState, state).model_count(
        reviewed_area.reviewed_area_id
    )
    n_boxes = base.execute(
        activemeasurement.count_unit_boxes,
        measurement,
        reviewed_area.reviewed_area_id,
        threshold,
    )
    return {
        **reviewed_area.serialize(),
        "expected_count": expected,
        "n_boxes": n_boxes,
        "draft_threshold": threshold,
    }, 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/upcoming-unit")
@login_required
@validate()
@query_permission_required("access")
def get_upcoming_unit(query: ActiveMeasurementQuery):
    """Prepare the crop of the unit after the one being reviewed.

    Called while a unit is reviewed, so the next one opens without waiting
    for its crop. Nothing is served: no unit is recorded and no box is
    drafted until `next-unit` serves it.

    Args:
        query: The survey whose active measurement is being reviewed.

    Returns:
        Tuple containing the serialized reviewed area and HTTP status 200, or
        an empty string and 204 when no further unit is known.

    Raises:
        MeasurementBlocked: The unit's source image is not in the bucket.
        ImageReadError: The source image could not be decoded.

    ---
    parameters:
      - name: survey_id
        in: query
        required: true
        schema:
          type: string
          format: uuid
        description: Survey whose active measurement is being reviewed.
    responses:
      200:
        description: The reviewed area served next, its crop in the bucket.
      204:
        description: >
          No further unit is known. The measurement is finished or about to
          be, has no proposal, or is waiting for a refit.
      401:
        description: Unauthorized.
      404:
        description: Survey or active measurement not found.
      409:
        description: The unit's source image is not in the bucket.
      500:
        description: Database, storage or image error.
    """
    survey = base.get(Survey, query.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    measurement = base.execute(activemeasurement.get_recent_measurement, survey_ids)
    if measurement.final_count is not None:
        return "", 204

    reviewed_area_id = base.execute(
        activemeasurement.upcoming_unit,
        measurement,
        proposal_store.load(measurement),
    )
    if reviewed_area_id is None:
        return "", 204

    reviewed_area = base.get(ReviewedArea, reviewed_area_id)
    tile_crops.ensure_crop(reviewed_area)
    return reviewed_area.serialize(), 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/estimate")
@login_required
@validate()
@query_permission_required("access")
def get_estimate(query: ActiveMeasurementQuery):
    """Retrieve the live estimate for a survey's active measurement.

    ---
    parameters:
      - name: survey_id
        in: query
        required: true
        type: string
        format: uuid
        description: Survey whose active measurement is being estimated.
    responses:
      200:
        description: >
          Running count, 95% interval, progress, and density over the measured
          area, and the abundance over the habitable area with its uncertainty
          by source once the survey terms are posted and a tile is reviewed.
          A survey without a measurement answers with status 'not prepared'
          and null figures.
      401:
        description: Unauthorized.
      404:
        description: Survey not found.
      500:
        description: Database error.
    """
    survey = base.get(Survey, query.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    try:
        measurement = base.execute(activemeasurement.get_recent_measurement, survey_ids)
    except ObjectNotFound:
        return activemeasurement.empty_estimate(survey.survey_id), 200

    state = proposal_store.load(measurement)
    terms = proposal_store.load_terms(measurement)
    area = (
        proposal_store.load_surveyed_area(measurement, state)
        if state is not None
        else None
    )

    estimate = base.execute(
        activemeasurement.live_estimate,
        measurement,
        state,
        lambda: proposal_store.vectors(measurement, cast(MeasurementState, state)),
        area,
    )

    # The abundance needs the terms, a reviewed tile, and the detector's boxes
    # on the ground, which are placed once per generation.
    if terms and state is not None and estimate["count"] is not None:
        estimate["abundance"] = base.execute(
            abundance.live_abundance,
            measurement,
            state,
            estimate,
            terms,
            proposal_store.load_boxes(measurement, state),
        )
    return estimate, 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/status")
@login_required
@validate()
@query_permission_required("access")
def get_status(query: ActiveMeasurementQuery):
    """Retrieve how far a survey's preparation for abundance estimation has come.

    ---
    parameters:
      - name: survey_id
        in: query
        required: true
        type: string
        format: uuid
        description: Survey whose preparation is reported.
    responses:
      200:
        description: >
          Counts of images, predictions, footprints and tiles, the measurement
          if one exists with its label, the detector, the proposal's
          generations and expected total, the survey terms, and the steps with
          their state and provenance. The terms step is optional: `ready`
          does not wait for it.
      401:
        description: Unauthorized.
      404:
        description: Survey not found.
      500:
        description: Database error.
    """
    survey = base.get(Survey, query.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    status = base.execute(activemeasurement.get_preparation, survey_ids)

    status["detector"] = None
    if status["images_with_predictions"] > 0:
        model = base.execute(activemeasurement.get_detection_model, survey.survey_id)
        boxes, images = base.execute(
            activemeasurement.count_detections, survey.survey_id, model.model_id
        )
        status["detector"] = {
            "name": model.name,
            "uuid": str(model.uuid),
            "boxes": boxes,
            "images": images,
        }

    state, terms = None, None
    if status["measurement"]:
        measurement = base.get(
            ActiveMeasurement, status["measurement"]["active_measurement_id"]
        )
        state = proposal_store.load(measurement)
        terms = proposal_store.load_terms(measurement)

    status["terms"] = None
    if terms is not None:
        status["terms"] = {
            "habitable_area_m2": terms.habitable_area_m2,
            "surveyed_area_m2": terms.surveyed_area_m2,
            "transects": len(terms.transects),
            "overlap_factor": terms.overlap_factor,
            "representation_sigma": terms.representation_sigma,
        }

    status["proposal"] = None
    if state is not None and state.generations:
        latest = state.generations[-1]
        status["proposal"] = {
            "generations": len(state.generations),
            "n_units": len(state.reviewed_area_ids),
            "expected_total": float(state.raw.sum()),
            "first_alpha": state.generations[0].alpha,
            "alpha": latest.alpha,
            "n_labels": latest.n_labels,
        }
    status["proposal_generations"] = len(state.generations) if state else 0
    status["steps"] = activemeasurement.preparation_steps(status)
    status["ready"] = all(
        step["done"] for step in status["steps"] if not step["optional"]
    )

    return status, 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/tiles")
@login_required
@validate()
@query_permission_required("access")
def get_tiles(query: ActiveMeasurementQuery):
    """Retrieve the active measurement reviewed areas (tiles) of a survey.

    ---
    parameters:
      - name: survey_id
        in: query
        required: true
        type: string
        format: uuid
        description: Survey whose tiles are listed.
    responses:
      200:
        description: List of tiles with reviewed_area_id, uuid, image_id and name.
      401:
        description: Unauthorized.
      404:
        description: Survey not found.
      500:
        description: Database error.
    """
    survey = base.get(Survey, query.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    return base.execute(activemeasurement.get_tiles, survey_ids), 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/<int:active_measurement_id>/proposals")
@activeMeasBp.get("/<uuid:active_measurement_id>/proposals")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def get_proposals(active_measurement_id: int | UUID):
    """Retrieve the proposal generations of an active measurement, oldest first.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
    responses:
      200:
        description: >
          List of generations with their label counts (empty if none exist).
      401:
        description: Unauthorized.
      404:
        description: Active measurement not found.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)

    if (state := proposal_store.load(measurement)) is None:
        return [], 200

    return [
        {
            "generation": generation.generation,
            "n_labels": generation.n_labels,
            "n_units": state.n_units,
            "model_id": generation.model_id,
            "alpha": generation.alpha,
        }
        for generation in state.generations
    ], 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/<int:active_measurement_id>")
@activeMeasBp.get("/<uuid:active_measurement_id>")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def get_by_id(active_measurement_id: int | UUID):
    """Retrieve an active measurement by its integer ID or UUID.

    Args:
        active_measurement_id: Primary key of the active measurement (integer ID or UUID).

    Returns:
        Tuple containing the serialized active measurement and HTTP status 200.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
    responses:
      200:
        description: Active measurement found and returned.
      400:
        description: Invalid ID format provided.
      401:
        description: User not authorized to access this active measurement.
      404:
        description: No active measurement found for the provided ID.
      500:
        description: Database error.
    """
    return base.get(ActiveMeasurement, active_measurement_id).serialize(), 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.get("/<int:active_measurement_id>/am-units")
@activeMeasBp.get("/<uuid:active_measurement_id>/am-units")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def get_am_units(active_measurement_id: int | UUID):
    """Retrieve all AM units associated with an active measurement.

    Args:
        active_measurement_id: Primary key of the parent active measurement (integer ID or UUID).

    Returns:
        Tuple containing list of serialized AM units and HTTP status 200.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the parent active measurement (integer ID or UUID).
    responses:
      200:
        description: List of AM units (returns empty list if none exist).
      400:
        description: Invalid ID format provided.
      401:
        description: User not authorized to access this active measurement.
      404:
        description: Parent active measurement not found.
      500:
        description: Database error.
    """
    am_units = base.get_children(AmUnit, ActiveMeasurement, active_measurement_id)
    return [unit.serialize() for unit in am_units], 200


# ---------------------------------------------------------------------------------------------------------------------------
# POST


@activeMeasBp.post("")
@login_required
@validate()
@body_permission_required("access")
def create(body: CreateActiveMeasurement):
    """Create a new active measurement.

    Args:
        body: Active measurement creation payload.

    Returns:
        Tuple containing the serialized created active measurement and HTTP status 201.

    ---
    parameters:
      - name: body
        in: body
        required: true
        type: CreateActiveMeasurement
        description: >
          Active measurement creation payload including survey_ids, label_ids,
          random_seed, and retraining_cadence.
    responses:
      201:
        description: Active measurement created successfully.
      400:
        description: Validation error or invalid payload.
      401:
        description: User not authorized to perform this action.
      409:
        description: Conflict or constraint violation.
      500:
        description: Database error.
    """
    return base.insert(ActiveMeasurement, body).serialize(), 201


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.post("/tiles")
@login_required
@validate()
@body_permission_required("access")
def create_tiles(body: CreateTilesReq):
    """Cut a survey's images into active measurement reviewed areas (tiles).

    ---
    parameters:
      - name: body
        in: body
        required: true
        type: CreateTilesReq
        description: >
          The survey to cut and, optionally, which of its images. Images that
          already have tiles are skipped.
    responses:
      201:
        description: >
          List of the survey's tiles with reviewed_area_id, uuid, image_id and
          name.
      401:
        description: Unauthorized.
      404:
        description: Survey not found.
      500:
        description: Database error.
    """
    survey = base.get(Survey, body.survey_id)
    survey_ids = Keyring(survey.survey_id, survey.uuid)

    tiles = base.execute(activemeasurement.create_tiles, survey_ids, body.image_ids)
    return tiles, 201


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.post("/<int:active_measurement_id>/proposals")
@activeMeasBp.post("/<uuid:active_measurement_id>/proposals")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
@validate()
@body_permission_required("access")
def create_proposal(body: CreateProposalReq, active_measurement_id: int | UUID):
    """Store the next proposal generation for an active measurement.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
      - name: body
        in: body
        required: true
        type: CreateProposalReq
        description: >
          Unit order, raw and shaped proposal vectors, the exponent that shaped
          it, and the labels it was fitted on.
    responses:
      201:
        description: Proposal stored.
      400:
        description: Validation error or invalid payload.
      401:
        description: Unauthorized.
      404:
        description: Active measurement not found.
      409:
        description: >
          Unit order or label count conflicts with the stored generations, or
          the generation is stored already.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)
    state = proposal_store.load(measurement)
    generation = len(state.generations) if state else 0

    try:
        proposal = Proposal(generation=generation, **body.model_dump())
    except ValueError as error:
        raise MeasurementBlocked(str(error))

    proposal_store.save(measurement, proposal)
    return {
        "generation": proposal.generation,
        "n_labels": proposal.n_labels,
    }, 201


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.post("/<int:active_measurement_id>/terms")
@activeMeasBp.post("/<uuid:active_measurement_id>/terms")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
@validate()
def create_terms(body: CreateTermsReq, active_measurement_id: int | UUID):
    """Compute and store the survey terms of a measurement's abundance.

    The surveyed area, each transect's area, and the overlap factor and
    representation of the detector's boxes at the draft threshold are computed
    from what is stored; the request carries what is not. Terms posted before
    are replaced.

    Args:
        body: The habitable area, and the surveyed area's standard deviation
            and draws from the georeferencing.
        active_measurement_id: Primary key of the active measurement (integer
            ID or UUID).

    Returns:
        Tuple of the terms' summary and HTTP status 201.

    Raises:
        MeasurementBlocked: No proposal is posted, the images have no
            transect, or a term is out of range.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
      - name: body
        in: body
        required: true
        schema:
          type: object
          required: [habitable_area_m2]
          properties:
            habitable_area_m2:
              type: number
              description: Habitable area of the herd unit, in square meters.
            area_sigma_m2:
              type: number
              description: Standard deviation of the surveyed area.
            area_draws:
              type: array
              items:
                type: number
              description: Draws of the surveyed area from the georeferencing.
    responses:
      201:
        description: >
          The terms stored: habitable and surveyed area, transects, overlap
          factor, representation, and the boxes they were taken from.
      400:
        description: Validation error.
      401:
        description: Unauthorized.
      404:
        description: Active measurement not found.
      409:
        description: >
          No proposal posted yet, the images have no transect, or a term is
          out of range.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)

    if (state := proposal_store.load(measurement)) is None:
        raise MeasurementBlocked(
            f"Active measurement {measurement.uuid} has no proposal; "
            "post generation 0 first."
        )

    boxes = proposal_store.load_boxes(measurement, state)
    terms = base.execute(
        abundance.prepare_terms,
        measurement,
        boxes,
        body.habitable_area_m2,
        body.area_sigma_m2,
        body.area_draws,
    )
    proposal_store.save_terms(measurement, terms)

    return {
        "habitable_area_m2": terms.habitable_area_m2,
        "surveyed_area_m2": terms.surveyed_area_m2,
        "transects": len(terms.transects),
        "overlap_factor": terms.overlap_factor,
        "representation_sigma": terms.representation_sigma,
        "n_units": terms.n_units,
        "boxes_placed": len(boxes),
    }, 201


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.post("/<int:active_measurement_id>/finish")
@activeMeasBp.post("/<uuid:active_measurement_id>/finish")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def finish(active_measurement_id: int | UUID):
    """Finish an active measurement at the reviewer's request.

    The estimate over the reviewed tiles is written as the final count and
    interval. The stop rule only recommends finishing; this is where a
    measurement with tiles left finishes. A tile served but not reviewed does
    not count and is served first if the measurement is resumed.

    Args:
        active_measurement_id: Primary key of the active measurement.

    Returns:
        Tuple containing the serialized finished measurement and HTTP status
        200.

    Raises:
        MeasurementBlocked: Without a proposal or a reviewed tile, or when
            the measurement is finished already.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
    responses:
      200:
        description: >
          The measurement, with its final count and interval.
      401:
        description: Unauthorized.
      404:
        description: Active measurement not found.
      409:
        description: >
          No proposal or no reviewed tile yet, or the measurement is finished
          already.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)
    state = proposal_store.load(measurement)

    finished = base.execute(
        activemeasurement.finish_measurement,
        measurement,
        state,
        lambda: proposal_store.vectors(measurement, cast(MeasurementState, state)),
    )
    proposal_store.retire(finished)
    return finished.serialize(), 200


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~


@activeMeasBp.post("/<int:active_measurement_id>/resume")
@activeMeasBp.post("/<uuid:active_measurement_id>/resume")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def resume(active_measurement_id: int | UUID):
    """Resume a finished active measurement so review continues.

    The final count and interval are cleared. Tiles are served in the same
    order from where the review stopped, a tile served but not reviewed
    first, so the estimate is the same as if it had never finished.

    Args:
        active_measurement_id: Primary key of the active measurement.

    Returns:
        Tuple containing the serialized measurement and HTTP status 200.

    Raises:
        MeasurementBlocked: When the measurement is not finished, or has no
            tiles left to review.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement (integer ID or UUID).
    responses:
      200:
        description: The measurement, without a final count.
      401:
        description: Unauthorized.
      404:
        description: Active measurement not found.
      409:
        description: The measurement is not finished, or no tiles are left.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)
    resumed = base.execute(
        activemeasurement.resume_measurement,
        measurement,
        proposal_store.load(measurement),
    )
    proposal_store.keep(resumed)
    return resumed.serialize(), 200


# ---------------------------------------------------------------------------------------------------------------------------
# PATCH


@activeMeasBp.patch("/<int:active_measurement_id>")
@activeMeasBp.patch("/<uuid:active_measurement_id>")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
@validate()
def update(body: UpdateActiveMeasurement, active_measurement_id: int | UUID):
    """Update an active measurement by integer ID or UUID (e.g. the cadence).

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement to update.
      - name: body
        in: body
        required: true
        type: UpdateActiveMeasurement
        description: Active measurement update payload.
    responses:
      200:
        description: Active measurement updated successfully.
      400:
        description: Validation error or invalid ID format.
      401:
        description: User not authorized to modify this active measurement.
      404:
        description: Active measurement record not found.
      500:
        description: Database error.
    """
    updated = base.update(ActiveMeasurement, active_measurement_id, body)
    return updated.serialize(), 200


# ---------------------------------------------------------------------------------------------------------------------------
# DELETE


@activeMeasBp.delete("/<int:active_measurement_id>")
@activeMeasBp.delete("/<uuid:active_measurement_id>")
@login_required
@path_permission_required(ActiveMeasurement, "active_measurement_id", "access")
def delete(active_measurement_id: int | UUID):
    """Delete an active measurement by integer ID or UUID.

    Args:
        active_measurement_id: Primary key of the active measurement to delete.

    Returns:
        Tuple containing empty string and HTTP status 204.

    ---
    parameters:
      - name: active_measurement_id
        in: path
        required: true
        schema:
          oneOf:
            - type: integer
              example: 1
            - type: string
              format: uuid
              example: "123e4567-e89b-12d3-a456-426614174000"
        description: Primary key of the active measurement to delete.
    responses:
      204:
        description: Active measurement deleted successfully.
      400:
        description: Invalid ID format.
      401:
        description: User not authorized to delete this active measurement.
      404:
        description: Active measurement not found.
      500:
        description: Database error.
    """
    measurement = base.get(ActiveMeasurement, active_measurement_id)
    base.delete(ActiveMeasurement, active_measurement_id)
    proposal_store.release(measurement)
    return "", 204
