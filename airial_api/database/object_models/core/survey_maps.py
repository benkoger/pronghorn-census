"""Request models of the survey map.

The survey map reads images, footprints, predictions and annotations and has
no table of its own, so only its requests are defined here.
"""

from uuid import UUID

from database.object_models.base import AuthTarget, IdQuery
from database.object_models.core.images import Image
from database.object_models.project_management.surveys import Survey

# ---------------------------------------------------------------------------------------------------------------------------


class SurveyMapQuery(IdQuery):
    """The survey whose map is drawn."""

    survey_id: UUID

    def auth_targets(self) -> list[AuthTarget]:
        """Return target survey for map query."""
        return [(Survey, self.survey_id)]


class OverlayQuery(IdQuery):
    """The image to draw onto the ground."""

    image_id: UUID

    def auth_targets(self) -> list[AuthTarget]:
        """Return target image for overlay query."""
        return [(Image, self.image_id)]


class ImageCropsQuery(IdQuery):
    """The image whose annotated animals are shown."""

    image_id: UUID

    def auth_targets(self) -> list[AuthTarget]:
        """Return target image for crop query."""
        return [(Image, self.image_id)]
