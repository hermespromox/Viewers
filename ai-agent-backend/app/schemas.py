from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Union, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SafeId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]
SafeText = Annotated[str, Field(min_length=1, max_length=500)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def reject_identifiers(value: str) -> str:
    # Structured IDs are accepted; free-form identifiers, dates, email and phone-like text are not.
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", value):
        raise ValueError("direct patient identifiers are not accepted")
    return value


def reject_phi_text(value: str) -> str:
    patterns = (
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        r"\b(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b",
        r"\b(?:\d{1,2}[/-]){2}\d{2,4}\b",
        r"\b(?:patient|subject)[ _-]?(?:name|dob|phone|email|address|mrn)\b",
    )
    if any(re.search(pattern, value, re.IGNORECASE) for pattern in patterns):
        raise ValueError("direct patient identifiers are not accepted")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SessionStart(StrictModel):
    study_id: SafeId

    @field_validator("study_id")
    @classmethod
    def no_phi(cls, value: str) -> str:
        return reject_identifiers(value)


class Coverage(StrictModel):
    observed_images: list[str] = Field(default_factory=list)
    observed_ranges: list[tuple[int, int]] = Field(default_factory=list)


class SessionState(StrictModel):
    id: str
    study_id: str
    status: Literal["active", "stopped", "finished"] = "active"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    coverage: Coverage = Field(default_factory=Coverage)
    memory: list[dict[str, Any]] = Field(default_factory=list)


class Point2D(StrictModel):
    """Bounded image-coordinate point with a Gemini-compatible object schema."""

    x: float = Field(ge=0, le=100000)
    y: float = Field(ge=0, le=100000)


class Geometry(StrictModel):
    type: Literal["point", "rectangle", "ellipse", "polyline"]
    x: float | None = Field(None, ge=0, le=100000)
    y: float | None = Field(None, ge=0, le=100000)
    width: float | None = Field(None, gt=0, le=100000)
    height: float | None = Field(None, gt=0, le=100000)
    points: list[Point2D] | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def required_coordinates(self) -> "Geometry":
        if self.type == "point" and (self.x is None or self.y is None):
            raise ValueError("point requires x and y")
        if self.type in {"rectangle", "ellipse"} and any(v is None for v in (self.x, self.y, self.width, self.height)):
            raise ValueError(f"{self.type} requires x, y, width and height")
        if self.type == "polyline" and not self.points:
            raise ValueError("polyline requires points")
        return self


BoundedCoordinate = Annotated[float, Field(ge=-100000, le=100000)]


class ViewerContext(StrictModel):
    """Small, allowlisted viewer state used to restore a finding's location."""

    series_id: SafeId | None = None
    displaySetInstanceUID: SafeId | None = None
    image_index: int | None = Field(None, ge=0, le=100000)
    orientation: Literal["axial", "coronal", "sagittal"] | None = None
    window_center: float | None = Field(None, ge=-100000, le=100000)
    window_width: float | None = Field(None, gt=0, le=200000)
    camera_focal_point: list[BoundedCoordinate] | None = Field(None, min_length=3, max_length=3)
    camera_scale: float | None = Field(None, gt=0, le=100000)
    image_uri: Annotated[str, Field(min_length=1, max_length=2048)] | None = None

    @field_validator("image_uri")
    @classmethod
    def safe_local_uri(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"blob", "cornerstone", "dicomfile", "local", "wadouri"}:
            raise ValueError("image_uri must use an allowlisted local viewer scheme")
        nested_target = parsed.path.lower().lstrip()
        if parsed.scheme.lower() != "blob" and nested_target.startswith(("http:", "https:", "dicomweb:")):
            raise ValueError("image_uri must not wrap a remote URL")
        if parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError("image_uri must not contain credentials, a query, or a fragment")
        return value


class FindingCreate(StrictModel):
    label: SafeText
    geometry: Geometry
    image_ref: SafeId | None = None
    # Compatibility only: this is an opaque reference, never a raw OHIF URI.
    image_id: SafeId | None = None
    viewer_context: ViewerContext | None = None

    @field_validator("label")
    @classmethod
    def no_phi(cls, value: str) -> str:
        return reject_phi_text(value)

    @model_validator(mode="after")
    def opaque_image_reference(self) -> "FindingCreate":
        if self.image_ref is None and self.image_id is None:
            raise ValueError("image_ref is required")
        if self.image_ref is not None and self.image_id is not None and self.image_ref != self.image_id:
            raise ValueError("image_ref and image_id must match")
        reference = self.image_ref or self.image_id
        self.image_ref = reference
        self.image_id = reference
        return self


class FindingUpdate(StrictModel):
    label: SafeText | None = None
    geometry: Geometry | None = None

    @field_validator("label")
    @classmethod
    def no_phi(cls, value: str | None) -> str | None:
        return reject_phi_text(value) if value is not None else None

    @model_validator(mode="after")
    def has_change(self) -> "FindingUpdate":
        if self.label is None and self.geometry is None:
            raise ValueError("an update is required")
        return self


class ReviewRequest(StrictModel):
    note: Annotated[str, Field(min_length=1, max_length=1000)]

    @field_validator("note")
    @classmethod
    def no_phi(cls, value: str) -> str:
        return reject_phi_text(value)


class Finding(StrictModel):
    id: str
    session_id: str
    label: str
    geometry: Geometry
    image_ref: str
    image_id: str
    viewer_context: ViewerContext | None = None
    status: Literal["pending", "confirmed", "rejected"] = "pending"
    review_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Event(StrictModel):
    sequence: int
    session_id: str
    type: str
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class GetExamTool(StrictModel):
    """Return de-identified metadata and current viewer state for the loaded exam."""


class ListSeriesTool(StrictModel):
    """List the de-identified DICOM series available in the current exam."""


class OpenSeriesTool(StrictModel):
    """Open a DICOM series in the active OHIF viewport."""

    series_id: SafeId = Field(description="Opaque Series Instance UID or viewer series identifier.")


class GotoSliceTool(StrictModel):
    """Navigate the active stack or volume to an absolute zero-based slice index."""

    index: int = Field(ge=0, le=100000, description="Zero-based target slice index.")


class MoveTool(StrictModel):
    """Move by a signed number of slices in the active series."""

    delta: int = Field(ge=-10000, le=10000, description="Signed relative slice offset.")


class ObserveTool(StrictModel):
    """Capture and visually inspect the current rendered viewport image."""

    image_id: SafeId = Field(description="Opaque identifier of the image being observed.")
    mime_type: Literal["image/jpeg", "image/png"] = Field("image/jpeg", description="Requested capture format.")


class ObserveRangeTool(StrictModel):
    """Capture up to 12 sampled viewport images from an inclusive slice range."""

    start: int = Field(ge=0, le=100000, description="Inclusive zero-based first slice.")
    end: int = Field(ge=0, le=100000, description="Inclusive zero-based last slice.")
    stride: int = Field(1, ge=1, le=100, description="Positive sampling interval.")

    @model_validator(mode="after")
    def ordered(self) -> "ObserveRangeTool":
        if self.end < self.start:
            raise ValueError("end must be at or after start")
        if ((self.end - self.start) // self.stride) + 1 > 12:
            raise ValueError("observe_range may request at most 12 images")
        return self


class SetWindowTool(StrictModel):
    """Set DICOM window center and width on the active viewport."""

    center: float = Field(ge=-100000, le=100000)
    width: float = Field(gt=0, le=200000)


class SetOrientationTool(StrictModel):
    """Set the active volume viewport to a standard anatomical orientation."""

    orientation: Literal["axial", "coronal", "sagittal"]


class GotoPositionTool(StrictModel):
    """Navigate to a DICOM patient-coordinate position in millimetres."""

    x: float = Field(ge=-100000, le=100000)
    y: float = Field(ge=-100000, le=100000)
    z: float = Field(ge=-100000, le=100000)


class ZoomRegionTool(StrictModel):
    """Zoom the active viewport to a rectangular image-coordinate region."""

    x: float = Field(ge=0, le=100000)
    y: float = Field(ge=0, le=100000)
    width: float = Field(gt=0, le=100000)
    height: float = Field(gt=0, le=100000)


class MeasureTool(StrictModel):
    """Create a viewer measurement from image-coordinate control points."""

    type: Literal["length", "angle", "bidirectional", "rectangle", "ellipse"]
    points: list[Point2D] = Field(min_length=2, max_length=4)


class MarkFindingTool(StrictModel):
    """Create a pending research finding linked to an image and geometry."""

    label: SafeText
    geometry: Geometry
    image_ref: SafeId | None = None
    image_id: SafeId | None = None

    @field_validator("label")
    @classmethod
    def no_phi(cls, value: str) -> str:
        return reject_phi_text(value)

    @model_validator(mode="after")
    def matching_references(self) -> "MarkFindingTool":
        if self.image_ref is not None and self.image_id is not None and self.image_ref != self.image_id:
            raise ValueError("image_ref and image_id must match")
        return self


class UpdateFindingTool(StrictModel):
    """Update the label and/or geometry of an existing pending finding."""

    finding_id: SafeId
    label: SafeText | None = None
    geometry: Geometry | None = None

    @field_validator("label")
    @classmethod
    def no_phi(cls, value: str | None) -> str | None:
        return reject_phi_text(value) if value is not None else None

    @model_validator(mode="after")
    def has_change(self) -> "UpdateFindingTool":
        if self.label is None and self.geometry is None:
            raise ValueError("an update is required")
        return self


class DiscardFindingTool(StrictModel):
    """Discard an existing pending finding."""

    finding_id: SafeId


class FinishExamTool(StrictModel):
    """Finish the exam review and provide a concise research-only summary."""

    summary: Annotated[str, Field(min_length=1, max_length=2000)]

    @field_validator("summary")
    @classmethod
    def no_phi(cls, value: str) -> str:
        return reject_phi_text(value)


ToolArguments = Union[GetExamTool, ListSeriesTool, OpenSeriesTool, GotoSliceTool, MoveTool, ObserveTool, ObserveRangeTool, SetWindowTool, SetOrientationTool, GotoPositionTool, ZoomRegionTool, MeasureTool, MarkFindingTool, UpdateFindingTool, DiscardFindingTool, FinishExamTool]
TOOL_MODELS: dict[str, type[StrictModel]] = {
    "get_exam": GetExamTool, "list_series": ListSeriesTool, "open_series": OpenSeriesTool,
    "goto_slice": GotoSliceTool, "move": MoveTool,
    "observe": ObserveTool, "observe_range": ObserveRangeTool, "set_window": SetWindowTool,
    "set_orientation": SetOrientationTool, "goto_position": GotoPositionTool,
    "zoom_region": ZoomRegionTool, "measure": MeasureTool,
    "mark_finding": MarkFindingTool, "update_finding": UpdateFindingTool,
    "discard_finding": DiscardFindingTool, "finish_exam": FinishExamTool,
}

# Legacy names remain accepted at the internal validation boundary for rolling
# upgrades, but are deliberately absent from TOOL_MODELS and model tool definitions.
TOOL_ALIASES: dict[str, type[StrictModel]] = {
    "list": ListSeriesTool, "open": OpenSeriesTool, "goto": GotoSliceTool,
    "mark": MarkFindingTool, "update": UpdateFindingTool,
    "discard": DiscardFindingTool, "finish": FinishExamTool,
}

# Import compatibility for backend callers; canonical class names are preferred.
ListTool = ListSeriesTool
OpenTool = OpenSeriesTool
GotoTool = GotoSliceTool
MarkTool = MarkFindingTool
UpdateTool = UpdateFindingTool
DiscardTool = DiscardFindingTool
FinishTool = FinishExamTool


class ToolCall(StrictModel):
    name: str
    arguments: dict[str, Any]
    id: str | None = None


def validate_tool_call(call: ToolCall) -> ToolArguments:
    model = TOOL_MODELS.get(call.name) or TOOL_ALIASES.get(call.name)
    if model is None:
        raise ValueError(f"tool is not allowlisted: {call.name}")
    return cast(ToolArguments, model.model_validate(call.arguments))
