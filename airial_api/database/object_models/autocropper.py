"""Pydantic request and query models for the autocropper pipeline."""

from typing import Any
from uuid import UUID

from pydantic import model_validator

from database.object_models.base import (
    AuthTarget,
    IdQuery,
    PrimaryKeyList,
    ResourceRequest,
)

from .core import Image, Prediction


class AutoCropperBatchQuery(IdQuery):
    """Query parameters for fetching a batch of candidate images to auto-crop."""

    survey_id: UUID
    herd_unit_id: UUID
    model_id: UUID
    label: list[int]
    batch_size: int
    min_confidence: float

    def auth_targets(self) -> list[AuthTarget]:
        """Return survey, herd unit, and model authorization targets."""
        from database.object_models.project_management.herd_units import HerdUnit
        from database.object_models.project_management.models import Model
        from database.object_models.project_management.surveys import Survey

        return [
            (Survey, self.survey_id),
            (HerdUnit, self.herd_unit_id),
            (Model, self.model_id),
        ]


class AutoCropReq(ResourceRequest):
    """Request model for auto-cropping an image with candidate predictions."""

    image_id: UUID
    predictions: list[Prediction]
    label_ids: PrimaryKeyList

    def auth_targets(self) -> list[AuthTarget]:
        """Return image and label authorization targets."""
        from database.object_models.project_management.labels import Label

        targets: list[AuthTarget] = [(Image, self.image_id)]
        if self.label_ids:
            targets.append((Label, self.label_ids))
        return targets

    @model_validator(mode="before")
    @classmethod
    def flatten_prediction_dimensions(cls, data: Any) -> Any:
        """Normalize incoming nested bounding box format to flat coordinates.

        Args:
            data: Raw input data dictionary or model attributes.

        Returns:
            Normalized data structure with flattened prediction bounding boxes.
        """
        if isinstance(data, dict) and "predictions" in data:
            flattened_predictions = []

            for pred in data["predictions"]:
                # If it's already an object, skip
                if not isinstance(pred, dict):
                    flattened_predictions.append(pred)
                    continue

                # Extract coordinates from the incoming nested JSON format
                dims = pred.get("dimensions", {})
                top_left = dims.get("top_left", [0, 0])
                bottom_right = dims.get("bottom_right", [0, 0])

                # Inject the flat variables the dataclass init expects
                pred["box_tx"] = top_left[0]
                pred["box_ty"] = top_left[1]
                pred["box_bx"] = bottom_right[0]
                pred["box_by"] = bottom_right[1]

                # Set a fallback default for DB fields missing in your json payload
                if "reviewed_by_user_id" not in pred:
                    pred["reviewed_by_user_id"] = 0

                flattened_predictions.append(pred)

            data["predictions"] = flattened_predictions
        return data
