"""Pydantic v2 schemas for strict validation and API serialization."""

from datetime import datetime, timezone
from enum import StrEnum
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class EventType(StrEnum):
    """Framework-independent lifecycle event categories."""

    WORKFLOW_STARTED = "workflow_started"
    INSTRUCTION_RECEIVED = "instruction_received"
    EXTERNAL_INPUT = "external_input"
    AGENT_INVOKED = "agent_invoked"
    TOOL_CALLED = "tool_called"
    TOOL_RESULT = "tool_result"
    AGENT_DELEGATED = "agent_delegated"
    MODEL_OUTPUT = "model_output"
    WORKFLOW_COMPLETED = "workflow_completed"
    ERROR_OCCURRED = "error_occurred"


class EpistemicStatus(StrEnum):
    """Distinguishes direct observations from inferred hypotheses."""

    OBSERVED_EVENT = "observed_event"
    RECORDED_INPUT = "recorded_input"
    RECORDED_TOOL_OUTPUT = "recorded_tool_output"


class EventProvenance(BaseModel):
    """Provenance metadata describing how and where an event was captured."""

    model_config = ConfigDict(extra="forbid")

    source_framework: str = Field(default="custom", min_length=1, max_length=64)
    ingestion_channel: str = Field(default="api", min_length=1, max_length=64)
    environment: str = Field(default="local", min_length=1, max_length=64)
    untrusted_input: bool = Field(
        default=False,
        description="Marks whether the event carries untrusted external content.",
    )


class EventIngestRequest(BaseModel):
    """Validated payload for ingesting a single observed agent event."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., min_length=1, max_length=128)
    trace_id: str = Field(..., min_length=1, max_length=128)
    parent_event_id: str | None = Field(default=None, min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    workflow_name: str | None = Field(default=None, min_length=1, max_length=255)
    event_type: EventType
    epistemic_status: EpistemicStatus = Field(default=EpistemicStatus.OBSERVED_EVENT)
    occurred_at: datetime
    input_summary: str | None = Field(default=None, max_length=4000)
    output_summary: str | None = Field(default=None, max_length=4000)
    tool_name: str | None = Field(default=None, min_length=1, max_length=128)
    tool_metadata: dict[str, Any] | None = Field(default=None)
    provenance: EventProvenance = Field(default_factory=EventProvenance)
    sequence_index: int | None = Field(default=None, ge=0)

    @field_validator("event_id", "trace_id", "agent_id")
    @classmethod
    def validate_required_identifier(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError(
                "Identifier must contain 1-128 characters from [A-Za-z0-9._:-]."
            )
        return value

    @field_validator("parent_event_id")
    @classmethod
    def validate_optional_identifier(cls, value: str | None) -> str | None:
        if value is not None and not IDENTIFIER_PATTERN.match(value):
            raise ValueError(
                "parent_event_id must contain 1-128 characters from [A-Za-z0-9._:-]."
            )
        return value

    @field_validator("occurred_at")
    @classmethod
    def normalize_occurred_at_to_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("occurred_at must include an explicit timezone offset (e.g. 'Z').")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_event_consistency(self) -> "EventIngestRequest":
        if self.parent_event_id is not None and self.parent_event_id == self.event_id:
            raise ValueError("parent_event_id cannot reference the event's own event_id.")

        if self.event_type in {EventType.TOOL_CALLED, EventType.TOOL_RESULT} and not self.tool_name:
            raise ValueError(
                "tool_name is required when event_type is 'tool_called' or 'tool_result'."
            )

        if self.tool_metadata is not None and len(self.tool_metadata) > 32:
            raise ValueError("tool_metadata cannot exceed 32 top-level keys.")

        return self


class EventResponse(BaseModel):
    """Serialized representation of a stored observed event."""

    model_config = ConfigDict(from_attributes=True)

    event_id: str
    trace_id: str
    parent_event_id: str | None
    agent_id: str
    event_type: str
    epistemic_status: str
    occurred_at: datetime
    ingested_at: datetime
    input_summary: str | None
    output_summary: str | None
    tool_name: str | None
    tool_metadata: dict[str, Any] | None
    provenance: dict[str, Any]
    payload_sha256: str
    sequence_index: int | None


class TraceSummaryResponse(BaseModel):
    """Summary metadata for a trace listing."""

    trace_id: str
    workflow_name: str | None
    root_agent_id: str | None
    status: str
    event_count: int
    created_at: datetime
    updated_at: datetime


class TraceListResponse(BaseModel):
    """Paginated collection of trace summaries."""

    total: int
    limit: int
    offset: int
    traces: list[TraceSummaryResponse]


class TraceDetailResponse(BaseModel):
    """Full trace record with its ordered observed events."""

    trace_id: str
    workflow_name: str | None
    root_agent_id: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    events: list[EventResponse]


class HealthResponse(BaseModel):
    """Service and database readiness response."""

    status: str
    service: str
    version: str
    database: str
