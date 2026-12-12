"""Unit and integration tests for TRACEGUARD Phase 1 backend."""

from fastapi.testclient import TestClient


def _sample_event(
    *,
    event_id: str = "evt-001",
    trace_id: str = "trace-001",
    parent_event_id: str | None = None,
    agent_id: str = "planner-agent",
    event_type: str = "workflow_started",
    occurred_at: str = "2026-12-12T08:00:00Z",
    tool_name: str | None = None,
) -> dict:
    return {
        "event_id": event_id,
        "trace_id": trace_id,
        "parent_event_id": parent_event_id,
        "agent_id": agent_id,
        "workflow_name": "customer-support-triage",
        "event_type": event_type,
        "epistemic_status": "observed_event",
        "occurred_at": occurred_at,
        "input_summary": "User ticket #4821 received",
        "output_summary": "Assigned to triage workflow",
        "tool_name": tool_name,
        "tool_metadata": {"latency_ms": 12} if tool_name else None,
        "provenance": {
            "source_framework": "custom",
            "ingestion_channel": "api",
            "environment": "test",
            "untrusted_input": False,
        },
        "sequence_index": 0,
    }


def test_health_endpoint_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "TRACEGUARD"
    assert body["database"] == "connected"


def test_ingest_event_creates_trace_and_persists_event(client: TestClient) -> None:
    payload = _sample_event()
    response = client.post("/api/v1/events", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert body["event_id"] == "evt-001"
    assert body["trace_id"] == "trace-001"
    assert body["epistemic_status"] == "observed_event"
    assert len(body["payload_sha256"]) == 64

    single = client.get("/api/v1/events/evt-001")
    assert single.status_code == 200
    assert single.json()["payload_sha256"] == body["payload_sha256"]


def test_ingest_parent_child_events_and_retrieve_ordered_trace(
    client: TestClient,
) -> None:
    root = _sample_event(
        event_id="evt-001",
        trace_id="trace-100",
        occurred_at="2026-12-12T08:00:00Z",
    )
    child = _sample_event(
        event_id="evt-002",
        trace_id="trace-100",
        parent_event_id="evt-001",
        agent_id="research-agent",
        event_type="tool_called",
        occurred_at="2026-12-12T08:00:02Z",
        tool_name="fetch_kb_article",
    )

    assert client.post("/api/v1/events", json=root).status_code == 201
    assert client.post("/api/v1/events", json=child).status_code == 201

    trace_res = client.get("/api/v1/traces/trace-100")
    assert trace_res.status_code == 200
    trace_body = trace_res.json()
    assert trace_body["trace_id"] == "trace-100"
    assert trace_body["root_agent_id"] == "planner-agent"
    assert [ev["event_id"] for ev in trace_body["events"]] == ["evt-001", "evt-002"]
    assert trace_body["events"][1]["parent_event_id"] == "evt-001"


def test_duplicate_event_id_returns_409(client: TestClient) -> None:
    payload = _sample_event(event_id="evt-dup")
    assert client.post("/api/v1/events", json=payload).status_code == 201
    dup = client.post("/api/v1/events", json=payload)
    assert dup.status_code == 409


def test_self_referential_parent_event_returns_422(client: TestClient) -> None:
    payload = _sample_event(event_id="evt-self", parent_event_id="evt-self")
    res = client.post("/api/v1/events", json=payload)
    assert res.status_code == 422


def test_cross_trace_parent_event_returns_422(client: TestClient) -> None:
    first = _sample_event(event_id="evt-a", trace_id="trace-a")
    second = _sample_event(
        event_id="evt-b", trace_id="trace-b", parent_event_id="evt-a"
    )
    assert client.post("/api/v1/events", json=first).status_code == 201
    res = client.post("/api/v1/events", json=second)
    assert res.status_code == 422


def test_tool_called_without_tool_name_returns_422(client: TestClient) -> None:
    payload = _sample_event(
        event_id="evt-bad-tool",
        event_type="tool_called",
        tool_name=None,
    )
    res = client.post("/api/v1/events", json=payload)
    assert res.status_code == 422


def test_unknown_extra_field_returns_422(client: TestClient) -> None:
    payload = _sample_event(event_id="evt-extra")
    payload["unexpected_field"] = "should_fail"
    res = client.post("/api/v1/events", json=payload)
    assert res.status_code == 422


def test_get_nonexistent_trace_returns_404(client: TestClient) -> None:
    res = client.get("/api/v1/traces/does-not-exist")
    assert res.status_code == 404


def test_list_traces_with_pagination_and_agent_filter(client: TestClient) -> None:
    assert (
        client.post(
            "/api/v1/events",
            json=_sample_event(
                event_id="evt-1",
                trace_id="trace-1",
                agent_id="agent-alpha",
                occurred_at="2026-12-12T08:00:00Z",
            ),
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/events",
            json=_sample_event(
                event_id="evt-2",
                trace_id="trace-2",
                agent_id="agent-beta",
                occurred_at="2026-12-12T08:01:00Z",
            ),
        ).status_code
        == 201
    )

    all_traces = client.get("/api/v1/traces?limit=1&offset=0").json()
    assert all_traces["total"] == 2
    assert len(all_traces["traces"]) == 1

    filtered = client.get("/api/v1/traces?agent_id=agent-beta").json()
    assert filtered["total"] == 1
    assert filtered["traces"][0]["trace_id"] == "trace-2"
