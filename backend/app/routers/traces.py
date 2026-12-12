"""Trace ingestion and retrieval API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    EventIngestRequest,
    EventResponse,
    TraceDetailResponse,
    TraceListResponse,
)
from app.services.event_store import (
    CrossTraceParentError,
    DuplicateEventError,
    get_event_by_id,
    get_trace_with_events,
    ingest_event,
    list_traces,
)

router = APIRouter(prefix="/api/v1", tags=["traces"])


@router.post(
    "/events",
    response_model=EventResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_event(
    payload: EventIngestRequest,
    db: Session = Depends(get_db),
) -> EventResponse:
    """Ingest a single structured agent event into a trace."""
    try:
        record = ingest_event(db, payload)
    except DuplicateEventError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except CrossTraceParentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return EventResponse.model_validate(record)


@router.get(
    "/events/{event_id}",
    response_model=EventResponse,
    status_code=status.HTTP_200_OK,
)
def read_event(
    event_id: str,
    db: Session = Depends(get_db),
) -> EventResponse:
    """Retrieve a single observed event by event_id."""
    record = get_event_by_id(db, event_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event '{event_id}' not found.",
        )
    return EventResponse.model_validate(record)


@router.get(
    "/traces",
    response_model=TraceListResponse,
    status_code=status.HTTP_200_OK,
)
def read_traces(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    agent_id: str | None = Query(default=None, min_length=1, max_length=128),
    db: Session = Depends(get_db),
) -> TraceListResponse:
    """List traces ordered by most recently updated."""
    total, traces = list_traces(db, limit=limit, offset=offset, agent_id=agent_id)
    return TraceListResponse(
        total=total,
        limit=limit,
        offset=offset,
        traces=traces,
    )


@router.get(
    "/traces/{trace_id}",
    response_model=TraceDetailResponse,
    status_code=status.HTTP_200_OK,
)
def read_trace_detail(
    trace_id: str,
    db: Session = Depends(get_db),
) -> TraceDetailResponse:
    """Retrieve a trace and its ordered observed events."""
    trace = get_trace_with_events(db, trace_id)
    if trace is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace '{trace_id}' not found.",
        )
    return TraceDetailResponse(
        trace_id=trace.trace_id,
        workflow_name=trace.workflow_name,
        root_agent_id=trace.root_agent_id,
        status=trace.status,
        created_at=trace.created_at,
        updated_at=trace.updated_at,
        events=[EventResponse.model_validate(ev) for ev in trace.events],
    )
