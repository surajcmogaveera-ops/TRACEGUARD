"""Event persistence, deduplication, and integrity hashing services."""

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import EventRecord, TraceRecord, utc_now
from app.schemas import EventIngestRequest, TraceSummaryResponse


class DuplicateEventError(Exception):
    """Raised when an event with an already-recorded event_id is ingested."""


class CrossTraceParentError(Exception):
    """Raised when parent_event_id belongs to a different trace_id."""


def compute_payload_sha256(payload: EventIngestRequest) -> str:
    """Compute a deterministic SHA-256 digest of the canonical event payload."""
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_event(db: Session, payload: EventIngestRequest) -> EventRecord:
    """Validate provenance invariants and persist a single observed event."""
    existing = db.get(EventRecord, payload.event_id)
    if existing is not None:
        raise DuplicateEventError(
            f"Event '{payload.event_id}' has already been recorded."
        )

    if payload.parent_event_id is not None:
        parent = db.get(EventRecord, payload.parent_event_id)
        if parent is not None and parent.trace_id != payload.trace_id:
            raise CrossTraceParentError(
                f"parent_event_id '{payload.parent_event_id}' belongs to trace "
                f"'{parent.trace_id}', not '{payload.trace_id}'."
            )

    trace = db.get(TraceRecord, payload.trace_id)
    now = utc_now()
    if trace is None:
        trace = TraceRecord(
            trace_id=payload.trace_id,
            workflow_name=payload.workflow_name,
            root_agent_id=payload.agent_id,
            status="active",
            created_at=now,
            updated_at=now,
        )
        db.add(trace)
    else:
        if trace.workflow_name is None and payload.workflow_name is not None:
            trace.workflow_name = payload.workflow_name
        trace.updated_at = now

    event = EventRecord(
        event_id=payload.event_id,
        trace_id=payload.trace_id,
        parent_event_id=payload.parent_event_id,
        agent_id=payload.agent_id,
        event_type=payload.event_type.value,
        epistemic_status=payload.epistemic_status.value,
        occurred_at=payload.occurred_at,
        ingested_at=now,
        input_summary=payload.input_summary,
        output_summary=payload.output_summary,
        tool_name=payload.tool_name,
        tool_metadata=payload.tool_metadata,
        provenance=payload.provenance.model_dump(mode="json"),
        payload_sha256=compute_payload_sha256(payload),
        sequence_index=payload.sequence_index,
    )
    db.add(event)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateEventError(
            f"Event '{payload.event_id}' could not be persisted due to a uniqueness conflict."
        ) from exc

    db.refresh(event)
    return event


def get_trace_with_events(db: Session, trace_id: str) -> TraceRecord | None:
    """Fetch a trace and all of its ordered events."""
    stmt = (
        select(TraceRecord)
        .options(selectinload(TraceRecord.events))
        .where(TraceRecord.trace_id == trace_id)
    )
    return db.execute(stmt).scalar_one_or_none()


def get_event_by_id(db: Session, event_id: str) -> EventRecord | None:
    """Fetch a single event record by its unique identifier."""
    return db.get(EventRecord, event_id)


def list_traces(
    db: Session,
    *,
    limit: int = 20,
    offset: int = 0,
    agent_id: str | None = None,
) -> tuple[int, list[TraceSummaryResponse]]:
    """Return paginated trace summaries with exact event counts."""
    base_filter = []
    if agent_id is not None:
        subq = select(EventRecord.trace_id).where(EventRecord.agent_id == agent_id)
        base_filter.append(TraceRecord.trace_id.in_(subq))

    count_stmt = select(func.count(TraceRecord.trace_id)).where(*base_filter)
    total = int(db.execute(count_stmt).scalar_one())

    event_count_subq = (
        select(
            EventRecord.trace_id.label("trace_id"),
            func.count(EventRecord.event_id).label("event_count"),
        )
        .group_by(EventRecord.trace_id)
        .subquery()
    )

    rows_stmt = (
        select(
            TraceRecord,
            func.coalesce(event_count_subq.c.event_count, 0).label("event_count"),
        )
        .outerjoin(
            event_count_subq, TraceRecord.trace_id == event_count_subq.c.trace_id
        )
        .where(*base_filter)
        .order_by(TraceRecord.updated_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = db.execute(rows_stmt).all()

    summaries = [
        TraceSummaryResponse(
            trace_id=trace.trace_id,
            workflow_name=trace.workflow_name,
            root_agent_id=trace.root_agent_id,
            status=trace.status,
            event_count=int(event_count),
            created_at=trace.created_at,
            updated_at=trace.updated_at,
        )
        for trace, event_count in rows
    ]
    return total, summaries
