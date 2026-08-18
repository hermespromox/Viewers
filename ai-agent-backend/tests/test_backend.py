import base64
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapter import AdapterResponse, OpenRouterAdapter
from app.config import Settings
from app.guardrails import GuardViolation, LoopGuard
from app.main import create_app
from app.schemas import (
    GotoSliceTool, MarkFindingTool, ObserveRangeTool, ObserveTool, OpenSeriesTool,
    SessionStart, ReviewRequest, TOOL_MODELS, ToolCall, ViewerContext, validate_tool_call,
)
from app.store import Conflict, MemoryStore


def test_schema_allowlists_and_phi_rejection():
    assert OpenSeriesTool(series_id="series-1").series_id == "series-1"
    assert GotoSliceTool(index=4).index == 4
    assert ObserveTool(image_id="img-1", mime_type="image/jpeg").mime_type == "image/jpeg"
    assert ObserveRangeTool(start=1, end=4, stride=2).stride == 2
    assert MarkFindingTool(label="candidate", geometry={"type": "point", "x": 1, "y": 2}).label == "candidate"
    with pytest.raises(ValidationError):
        SessionStart(study_id="John Smith 01/02/1980")
    with pytest.raises(ValidationError):
        ReviewRequest(note="contact patient@example.org")
    with pytest.raises(ValidationError):
        ObserveTool(image_id="x", mime_type="image/svg+xml")
    with pytest.raises(ValidationError):
        GotoSliceTool(index=-1)
    with pytest.raises(ValueError):
        validate_tool_call(ToolCall(name="shell", arguments={}))


def test_all_tool_contracts_parse():
    samples = {
        "get_exam": {}, "list_series": {}, "open_series": {"series_id": "s1"},
        "goto_slice": {"index": 3},
        "move": {"delta": -2}, "observe": {"image_id": "i1"},
        "observe_range": {"start": 0, "end": 3},
        "set_window": {"center": 40, "width": 400},
        "set_orientation": {"orientation": "axial"},
        "goto_position": {"x": 1, "y": 2, "z": 3},
        "zoom_region": {"x": 1, "y": 2, "width": 10, "height": 20},
        "measure": {"type": "length", "points": [{"x": 1, "y": 2}, {"x": 3, "y": 4}]},
        "mark_finding": {"label": "candidate", "geometry": {"type": "point", "x": 1, "y": 2}},
        "update_finding": {"finding_id": "f1", "label": "revised"},
        "discard_finding": {"finding_id": "f1"},
        "finish_exam": {"summary": "review complete"},
    }
    assert list(TOOL_MODELS) == list(samples)
    for name, arguments in samples.items():
        assert validate_tool_call(ToolCall(name=name, arguments=arguments))
    with pytest.raises(ValidationError, match="at most 12"):
        ObserveRangeTool(start=0, end=12)
    assert ObserveRangeTool(start=0, end=22, stride=2).end == 22


def test_adapter_exposes_only_canonical_tools_with_strict_described_schemas():
    definitions = OpenRouterAdapter(Settings(openrouter_api_key="x")).tool_definitions()
    assert [item["function"]["name"] for item in definitions] == list(TOOL_MODELS)
    assert all(item["function"]["description"] for item in definitions)
    assert all(item["function"]["parameters"]["additionalProperties"] is False for item in definitions)
    assert "prefixItems" not in json.dumps(definitions)
    assert not {"list", "open", "goto", "mark", "update", "discard", "finish"} & {
        item["function"]["name"] for item in definitions
    }


def test_adapter_parses_openrouter_tool_calls_and_multimodal_request():
    adapter = OpenRouterAdapter(Settings(openrouter_api_key="test-secret"))
    response = {"choices": [{"message": {"content": "", "tool_calls": [{
        "id": "call-1", "type": "function",
        "function": {"name": "goto_slice", "arguments": '{"index": 7}'},
    }]}}], "usage": {"prompt_tokens": 10, "completion_tokens": 4, "cost": 0.002}}
    parsed = adapter.parse_response(response)
    assert parsed.tool_calls[0].arguments == {"index": 7}
    assert parsed.assistant_message["tool_calls"][0]["function"]["arguments"] == '{"index": 7}'
    request = adapter.build_request([{"role": "user", "content": "inspect"}], [
        {"mime_type": "image/jpeg", "data": "YWJj"}
    ])
    content = request["messages"][-1]["content"]
    assert content[-1]["image_url"]["url"] == "data:image/jpeg;base64,YWJj"
    assert request["model"] == "google/gemini-3.7-flash"
    assert "test-secret" not in json.dumps(request)


def test_adapter_rejects_bad_tool_json():
    adapter = OpenRouterAdapter(Settings(openrouter_api_key="x"))
    response = {"choices": [{"message": {"tool_calls": [{"id": "x", "function": {
        "name": "goto_slice", "arguments": "not-json"}}]}}]}
    with pytest.raises(ValueError):
        adapter.parse_response(response)


def test_loop_guards_steps_images_cost_and_repetition():
    guard = LoopGuard(max_steps=2, max_images=2, max_cost_usd=0.01, max_repetitions=2)
    guard.record_step("goto", {"index": 1}, images=1, cost_usd=0.002)
    guard.record_step("goto", {"index": 1}, images=1, cost_usd=0.002)
    with pytest.raises(GuardViolation, match="repetition"):
        guard.record_step("goto", {"index": 1})
    with pytest.raises(GuardViolation, match="steps"):
        LoopGuard(max_steps=0).record_step("list", {})
    with pytest.raises(GuardViolation, match="images"):
        LoopGuard(max_images=0).record_step("observe", {}, images=1)
    with pytest.raises(GuardViolation, match="cost"):
        LoopGuard(max_cost_usd=0).record_step("list", {}, cost_usd=.01)
    cost_guard = LoopGuard(max_cost_usd=0.01)
    cost_guard.record_cost(0.006)
    with pytest.raises(GuardViolation, match="cost"):
        cost_guard.record_cost(0.005)


@pytest.fixture
def client():
    return TestClient(create_app(Settings(cors_origins=["http://viewer.test"], openrouter_api_key=None)))


def test_health_and_session_lifecycle(client):
    assert client.get("/health").json() == {"status": "ok"}
    start = client.post("/sessions", json={"study_id": "study-123"})
    assert start.status_code == 201
    sid = start.json()["id"]
    state = client.get(f"/sessions/{sid}").json()
    assert state["status"] == "active"
    assert state["coverage"] == {"observed_images": [], "observed_ranges": []}
    stopped = client.post(f"/sessions/{sid}/stop")
    assert stopped.json()["status"] == "stopped"
    assert client.post(f"/sessions/{sid}/stop").status_code == 409
    assert client.get("/sessions/missing").status_code == 404


def test_findings_review_workflow_and_events(client):
    sid = client.post("/sessions", json={"study_id": "study-123"}).json()["id"]
    finding = client.post(f"/sessions/{sid}/findings", json={
        "label": "candidate region", "geometry": {"type": "point", "x": 2, "y": 4},
        "image_id": "image-2",
    })
    assert finding.status_code == 201
    fid = finding.json()["id"]
    assert client.post(f"/sessions/{sid}/findings/{fid}/confirm").json()["status"] == "confirmed"
    assert client.post(f"/sessions/{sid}/findings/{fid}/review", json={"note": "reviewed"}).json()["review_note"] == "reviewed"
    assert len(client.get(f"/sessions/{sid}/findings").json()) == 1
    assert client.get(f"/sessions/{sid}/events?after=0").json()[-1]["type"] == "finding.reviewed"
    assert client.post(f"/sessions/{sid}/findings/{fid}/reject").json()["status"] == "rejected"


def test_cors_is_configured(client):
    response = client.options("/health", headers={
        "Origin": "http://viewer.test", "Access-Control-Request-Method": "GET"
    })
    assert response.headers["access-control-allow-origin"] == "http://viewer.test"


def test_websocket_replays_and_streams_events(client):
    sid = client.post("/sessions", json={"study_id": "study-123"}).json()["id"]
    with client.websocket_connect(f"/ws/sessions/{sid}?after=0") as ws:
        first = ws.receive_json()
        assert first["type"] == "session.started"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "coverage.observe", "image_id": "img-7"})
        event = ws.receive_json()
        assert event["type"] == "coverage.updated"
    state = client.get(f"/sessions/{sid}").json()
    assert state["coverage"]["observed_images"] == ["img-7"]


def test_websocket_range_updates_coverage(client):
    sid = client.post("/sessions", json={"study_id": "study-456"}).json()["id"]
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "coverage.observe_range", "start": 2, "end": 8})
        assert ws.receive_json()["type"] == "coverage.updated"
    assert client.get(f"/sessions/{sid}").json()["coverage"]["observed_ranges"] == [[2, 8]]


class FakeAdapter(OpenRouterAdapter):
    def __init__(self, settings):
        super().__init__(settings)
        self.turn = 0

    async def complete(self, messages, images=None):
        self.turn += 1
        if self.turn == 1:
            return AdapterResponse(tool_calls=[ToolCall(id="call-goto", name="goto_slice", arguments={"index": 2})])
        return AdapterResponse(tool_calls=[ToolCall(id="call-finish", name="finish_exam", arguments={"summary": "review complete"})])


def test_review_start_tool_result_completion_contract():
    app = create_app(Settings(openrouter_api_key=None, tool_timeout_seconds=1))
    app.state.adapter_factory = FakeAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "study-123"}).json()["id"]
    image = "data:image/png;base64,iVBORw0KGgo="
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {"imageIndex": 0}, "image": image})
        requested = ws.receive_json()
        assert requested["type"] == "tool.requested"
        assert requested["data"] == {"call_id": "call-goto", "name": "goto_slice", "arguments": {"index": 2}}
        ws.send_json({"type": "tool.result", "call_id": "call-goto", "result": {"imageIndex": 2}})
        requested = ws.receive_json()
        assert requested["data"]["call_id"] == "call-finish"
        ws.send_json({"type": "tool.result", "call_id": "call-finish", "result": {"ok": True}})
        assert ws.receive_json()["type"] == "session.finished"
    state = client.get(f"/sessions/{sid}").json()
    assert state["status"] == "finished"
    assert any(item["kind"] == "tool_result" for item in state["memory"])


def _receive_tool_request(ws):
    for _ in range(10):
        message = ws.receive_json()
        if message.get("type") == "tool.requested":
            return message
    raise AssertionError("tool.requested was not received")


def test_websocket_observe_range_validates_and_forwards_twelve_top_level_images():
    class RangeAdapter(OpenRouterAdapter):
        turn = 0
        snapshots = []

        async def complete(self, messages, images=None):
            type(self).snapshots.append(json.loads(json.dumps(messages)))
            type(self).turn += 1
            if type(self).turn == 1:
                return AdapterResponse(tool_calls=[ToolCall(
                    id="call-range", name="observe_range", arguments={"start": 0, "end": 11}
                )])
            return AdapterResponse(tool_calls=[ToolCall(
                id="call-finish", name="finish_exam", arguments={"summary": "range reviewed"}
            )])

    app = create_app(Settings(openrouter_api_key=None, tool_timeout_seconds=1))
    app.state.adapter_factory = RangeAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "study-range"}).json()["id"]
    image = "data:image/png;base64,iVBORw0KGgo="
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": image})
        requested = _receive_tool_request(ws)
        assert requested["data"]["name"] == "observe_range"
        ws.send_json({
            "type": "tool.result", "call_id": "call-range", "result": {"ok": True},
            "images": [image] * 13,
        })
        assert ws.receive_json()["type"] == "error"
        ws.send_json({
            "type": "tool.result", "call_id": "call-range", "result": {"ok": True},
            "images": [image] * 12,
        })
        requested = _receive_tool_request(ws)
        assert requested["data"]["name"] == "finish_exam"
        ws.send_json({"type": "tool.result", "call_id": "call-finish", "result": {"ok": True}})
        while ws.receive_json()["type"] != "session.finished":
            pass

    followup = RangeAdapter.snapshots[1][-1]
    assert followup["role"] == "user"
    assert len(followup["content"]) == 13
    assert client.get(f"/sessions/{sid}").json()["coverage"]["observed_ranges"] == [[0, 11]]


def test_canonical_finding_mutations_and_finish_exam_update_store():
    app = create_app(Settings(openrouter_api_key=None, tool_timeout_seconds=1))
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "study-mutations"}).json()["id"]
    existing = client.post(f"/sessions/{sid}/findings", json={
        "label": "old", "geometry": {"type": "point", "x": 1, "y": 2}, "image_id": "image-old",
    }).json()

    class MutationAdapter(OpenRouterAdapter):
        turn = 0

        async def complete(self, messages, images=None):
            type(self).turn += 1
            calls = [
                ToolCall(id="mark", name="mark_finding", arguments={
                    "label": "new", "geometry": {"type": "point", "x": 3, "y": 4}, "image_id": "image-new",
                }),
                ToolCall(id="update", name="update_finding", arguments={
                    "finding_id": existing["id"], "label": "revised",
                }),
                ToolCall(id="discard", name="discard_finding", arguments={"finding_id": existing["id"]}),
                ToolCall(id="finish", name="finish_exam", arguments={"summary": "mutations complete"}),
            ]
            return AdapterResponse(tool_calls=[calls[type(self).turn - 1]])

    app.state.adapter_factory = MutationAdapter
    image = "data:image/png;base64,iVBORw0KGgo="
    with client.websocket_connect(f"/ws/sessions/{sid}?after=2") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": image})
        for call_id in ("mark", "update", "discard", "finish"):
            requested = _receive_tool_request(ws)
            assert requested["data"]["call_id"] == call_id
            ws.send_json({"type": "tool.result", "call_id": call_id, "result": {"ok": True}})
        while ws.receive_json()["type"] != "session.finished":
            pass

    findings = client.get(f"/sessions/{sid}/findings").json()
    assert [(item["label"], item["image_id"]) for item in findings] == [("new", "image-new")]
    assert client.get(f"/sessions/{sid}").json()["status"] == "finished"
    event_types = [item["type"] for item in client.get(f"/sessions/{sid}/events").json()]
    assert {"finding.created", "finding.updated", "finding.discarded", "session.finished"} <= set(event_types)


@pytest.mark.anyio
async def test_adapter_serializes_assistant_tool_calls_before_matching_results():
    class RecordingAdapter(OpenRouterAdapter):
        calls = 0
        snapshots = []

        async def complete(self, messages, images=None):
            self.snapshots.append(json.loads(json.dumps(messages)))
            self.calls += 1
            if self.calls == 1:
                return AdapterResponse(
                    content="thinking",
                    reasoning_details=[{"type": "reasoning.text", "text": "reason"}],
                    tool_calls=[ToolCall(id="call-1", name="goto_slice", arguments={"index": 3})],
                )
            return AdapterResponse(content="done")

    adapter = RecordingAdapter(Settings(openrouter_api_key="x"))
    await adapter.run_tool_loop(
        [{"role": "user", "content": "inspect"}],
        lambda _name, _args: _async_result({"imageIndex": 3}),
        LoopGuard(),
    )
    conversation = adapter.snapshots[1]
    assert conversation[-2]["role"] == "assistant"
    assert conversation[-2]["tool_calls"][0]["id"] == "call-1"
    assert "reasoning_details" not in conversation[-2]
    assert conversation[-1]["role"] == "tool"
    assert conversation[-1]["tool_call_id"] == "call-1"


@pytest.mark.anyio
async def test_adapter_sends_observation_image_as_followup_user_content():
    image = "data:image/png;base64,iVBORw0KGgo="

    class RecordingAdapter(OpenRouterAdapter):
        calls = 0
        snapshots = []

        async def complete(self, messages, images=None):
            self.snapshots.append(json.loads(json.dumps(messages)))
            self.calls += 1
            if self.calls == 1:
                return AdapterResponse(
                    tool_calls=[ToolCall(id="call-observe", name="observe", arguments={"image_id": "image-1"})]
                )
            return AdapterResponse(content="done")

    async def execute(_name, _args, _call_id):
        return {"ok": True, "_image": image}

    adapter = RecordingAdapter(Settings(openrouter_api_key="x"))
    await adapter.run_tool_loop(
        [{"role": "user", "content": "inspect"}],
        execute,
        LoopGuard(),
    )
    conversation = adapter.snapshots[1]
    assert [item["role"] for item in conversation[-3:]] == ["assistant", "tool", "user"]
    assert isinstance(conversation[-2]["content"], str)
    assert conversation[-1]["content"][1]["image_url"]["url"] == image


@pytest.mark.anyio
async def test_adapter_serializes_all_observe_range_images_and_counts_same_bound():
    images = [f"data:image/png;base64,image-{index}" for index in range(12)]

    class RecordingAdapter(OpenRouterAdapter):
        calls = 0
        snapshots = []

        async def complete(self, messages, images=None):
            self.snapshots.append(json.loads(json.dumps(messages)))
            self.calls += 1
            if self.calls == 1:
                return AdapterResponse(tool_calls=[ToolCall(
                    id="call-range", name="observe_range", arguments={"start": 0, "end": 11}
                )])
            return AdapterResponse(content="done")

    async def execute(_name, _args, _call_id):
        return {"ok": True, "_images": list(images)}

    adapter = RecordingAdapter(Settings(openrouter_api_key="x"))
    guard = LoopGuard(max_images=12)
    await adapter.run_tool_loop([{"role": "user", "content": "inspect"}], execute, guard)
    content = adapter.snapshots[1][-1]["content"]
    assert [item["image_url"]["url"] for item in content[1:]] == images
    assert guard.images == 12

    too_many = images + ["data:image/png;base64,extra"]

    class TooManyAdapter(OpenRouterAdapter):
        async def complete(self, messages, images=None):
            return AdapterResponse(tool_calls=[ToolCall(
                id="call-range", name="observe_range", arguments={"start": 0, "end": 11}
            )])

    with pytest.raises(ValueError, match="between 1 and 12"):
        await TooManyAdapter(Settings(openrouter_api_key="x")).run_tool_loop(
            [{"role": "user", "content": "inspect"}],
            lambda *_args: _async_result({"_images": too_many}),
            LoopGuard(),
        )


async def _async_result(value):
    return value


def test_websocket_rejects_invalid_and_oversized_images_and_unknown_messages(client):
    sid = client.post("/sessions", json={"study_id": "study-safe"}).json()["id"]
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": "data:image/svg+xml;base64,PHN2Zz4="})
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "review.start", "viewport": {}, "image": "data:image/png;base64," + "A" * 7_000_000})
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "not.allowed", "image": "secret-body"})
        assert ws.receive_json() == {"type": "error", "detail": "message type is not allowlisted"}


def test_finished_findings_remain_human_editable_but_stopped_findings_do_not(client):
    sid = client.post("/sessions", json={"study_id": "study-finished"}).json()["id"]
    finding = client.post(f"/sessions/{sid}/findings", json={
        "label": "candidate", "geometry": {"type": "point", "x": 1, "y": 2},
        "image_ref": "opaque-1",
    }).json()
    client.app.state.store.finish_session(sid, "done")

    updated = client.patch(f"/sessions/{sid}/findings/{finding['id']}", json={
        "label": "human revised", "geometry": {"type": "point", "x": 3, "y": 4},
    })
    assert updated.status_code == 200
    assert updated.json()["label"] == "human revised"
    assert client.post(f"/sessions/{sid}/findings/{finding['id']}/confirm").status_code == 200
    assert client.post(f"/sessions/{sid}/findings/{finding['id']}/review", json={"note": "human review"}).status_code == 200
    rejected = client.post(f"/sessions/{sid}/findings/{finding['id']}/reject")
    assert rejected.status_code == 200

    mutation_events = [event for event in client.get(f"/sessions/{sid}/events").json() if event["type"].startswith("finding.")]
    assert all("finding" in event["data"] for event in mutation_events if event["type"] != "finding.created")
    assert mutation_events[-1]["data"]["finding"]["status"] == "rejected"

    stopped_sid = client.post("/sessions", json={"study_id": "study-stopped"}).json()["id"]
    stopped_finding = client.post(f"/sessions/{stopped_sid}/findings", json={
        "label": "candidate", "geometry": {"type": "point", "x": 1, "y": 2},
        "image_ref": "opaque-2",
    }).json()
    client.post(f"/sessions/{stopped_sid}/stop")
    assert client.patch(f"/sessions/{stopped_sid}/findings/{stopped_finding['id']}", json={"label": "no"}).status_code == 409
    assert client.post(f"/sessions/{stopped_sid}/findings/{stopped_finding['id']}/confirm").status_code == 409


def test_viewer_context_is_bounded_and_rejects_remote_or_credentialed_uris():
    context = ViewerContext(
        series_id="series-1", displaySetInstanceUID="display-1", image_index=7,
        orientation="axial", window_center=40, window_width=400,
        camera_focal_point=[1, 2, 3], camera_scale=1.5,
        image_uri="wadouri:local-file.dcm",
    )
    assert context.image_index == 7
    with pytest.raises(ValidationError):
        ViewerContext(image_uri="https://pacs.test/image")
    with pytest.raises(ValidationError):
        ViewerContext(image_uri="wadouri:local-file.dcm?token=secret")
    with pytest.raises(ValidationError):
        ViewerContext(series_id="s", arbitrary_metadata={"PatientName": "x"})


def test_adapter_aggregate_image_budget_and_initial_loopguard_count():
    payload = base64.b64encode(b"x" * 600).decode()
    adapter = OpenRouterAdapter(Settings(openrouter_api_key="x", max_image_bytes=1024, max_total_image_bytes=1024))
    with pytest.raises(ValueError, match="aggregate"):
        adapter.build_request([{"role": "user", "content": "inspect"}], [
            {"mime_type": "image/png", "data": payload},
            {"mime_type": "image/png", "data": payload},
        ])

    class NeverCalled(OpenRouterAdapter):
        async def complete(self, messages, images=None):
            raise AssertionError("initial image guard must run before model request")

    with pytest.raises(GuardViolation, match="images"):
        import asyncio
        asyncio.run(NeverCalled(Settings(openrouter_api_key="x")).run_tool_loop(
            [{"role": "user", "content": "inspect"}],
            lambda *_args: _async_result({}),
            LoopGuard(max_images=0),
            images=[{"mime_type": "image/png", "data": "eA=="}],
        ))

    store = MemoryStore()
    sid = store.create_session(SessionStart(study_id="budget-study")).id
    store.reserve_image_bytes(sid, 600, 1024)
    with pytest.raises(Conflict, match="session image byte budget"):
        store.reserve_image_bytes(sid, 500, 1024)


def test_tool_result_rejects_aggregate_image_bytes():
    class AggregateAdapter(OpenRouterAdapter):
        async def complete(self, messages, images=None):
            return AdapterResponse(tool_calls=[ToolCall(
                id="aggregate", name="observe_range", arguments={"start": 0, "end": 1}
            )])

    app = create_app(Settings(
        openrouter_api_key=None, tool_timeout_seconds=1,
        max_image_bytes=1024, max_total_image_bytes=1024,
    ))
    app.state.adapter_factory = AggregateAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "aggregate-study"}).json()["id"]
    initial = "data:image/png;base64,iVBORw0KGgo="
    large = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 592).decode()
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": initial})
        assert _receive_tool_request(ws)["data"]["call_id"] == "aggregate"
        ws.send_json({
            "type": "tool.result", "call_id": "aggregate", "result": {"ok": True},
            "images": [large, large],
        })
        error = ws.receive_json()
        assert error == {"type": "error", "detail": "aggregate image payload is too large"}


def test_review_requires_active_session(client):
    image = "data:image/png;base64,iVBORw0KGgo="
    stopped_sid = client.post("/sessions", json={"study_id": "inactive-review"}).json()["id"]
    client.post(f"/sessions/{stopped_sid}/stop")
    with client.websocket_connect(f"/ws/sessions/{stopped_sid}?after=2") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": image})
        error = ws.receive_json()
        assert error["type"] == "error"
        assert "not active" in error["detail"]


def test_session_review_lock_spans_connections_and_releases_on_disconnect():
    class WaitingAdapter(OpenRouterAdapter):
        async def complete(self, messages, images=None):
            return AdapterResponse(tool_calls=[ToolCall(id="wait", name="goto_slice", arguments={"index": 1})])

    app = create_app(Settings(openrouter_api_key=None, tool_timeout_seconds=5))
    app.state.adapter_factory = WaitingAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "lock-study"}).json()["id"]
    image = "data:image/png;base64,iVBORw0KGgo="
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as first:
        first.send_json({"type": "review.start", "viewport": {}, "image": image})
        assert _receive_tool_request(first)["data"]["call_id"] == "wait"
        with client.websocket_connect(f"/ws/sessions/{sid}?after=2") as second:
            second.send_json({"type": "review.start", "viewport": {}, "image": image})
            error = second.receive_json()
            assert error == {"type": "error", "detail": "review is already running"}

    # Closing the owner connection cancels the task and releases the claim.
    after = len(client.get(f"/sessions/{sid}/events").json())
    with client.websocket_connect(f"/ws/sessions/{sid}?after={after}") as third:
        third.send_json({"type": "review.start", "viewport": {}, "image": image})
        assert _receive_tool_request(third)["data"]["call_id"] == "wait"


def test_mark_finding_persists_only_sanitized_context_and_opaque_reference():
    class ContextAdapter(OpenRouterAdapter):
        turn = 0

        async def complete(self, messages, images=None):
            type(self).turn += 1
            if type(self).turn == 1:
                return AdapterResponse(tool_calls=[ToolCall(id="mark-context", name="mark_finding", arguments={
                    "label": "candidate", "geometry": {"type": "point", "x": 4, "y": 5},
                })])
            return AdapterResponse(tool_calls=[ToolCall(id="finish-context", name="finish_exam", arguments={"summary": "done"})])

    app = create_app(Settings(openrouter_api_key=None, tool_timeout_seconds=1))
    app.state.adapter_factory = ContextAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "context-study"}).json()["id"]
    image = "data:image/png;base64,iVBORw0KGgo="
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": image})
        assert _receive_tool_request(ws)["data"]["call_id"] == "mark-context"
        ws.send_json({
            "type": "tool.result", "call_id": "mark-context",
            "result": {
                "ok": True,
                "image_id": "wadouri:local-image.dcm",
                "arbitrary_metadata": {"PatientName": "must-not-persist"},
                "viewer_context": {
                    "series_id": "series-7", "displaySetInstanceUID": "display-7", "image_index": 9,
                    "orientation": "coronal", "window_center": 50, "window_width": 350,
                    "camera_focal_point": [1, 2, 3], "camera_scale": 2,
                    "image_uri": "wadouri:local-image.dcm",
                    "PatientName": "must-not-persist",
                },
            },
        })
        assert _receive_tool_request(ws)["data"]["call_id"] == "finish-context"
        ws.send_json({"type": "tool.result", "call_id": "finish-context", "result": {"ok": True}})
        while ws.receive_json()["type"] != "session.finished":
            pass

    finding = client.get(f"/sessions/{sid}/findings").json()[0]
    assert finding["image_ref"].startswith("image-")
    assert finding["image_id"] == finding["image_ref"]
    assert finding["viewer_context"]["displaySetInstanceUID"] == "display-7"
    state = client.get(f"/sessions/{sid}").json()
    mark_memory = next(item for item in state["memory"] if item.get("call_id") == "mark-context")
    assert "arbitrary_metadata" not in mark_memory["result"]
    assert "image_id" not in mark_memory["result"]


def test_review_prompt_treats_dicom_content_as_untrusted():
    class PromptAdapter(OpenRouterAdapter):
        messages = None

        async def complete(self, messages, images=None):
            type(self).messages = json.loads(json.dumps(messages))
            return AdapterResponse(content="done")

    app = create_app(Settings(openrouter_api_key=None))
    app.state.adapter_factory = PromptAdapter
    client = TestClient(app)
    sid = client.post("/sessions", json={"study_id": "prompt-study"}).json()["id"]
    with client.websocket_connect(f"/ws/sessions/{sid}?after=1") as ws:
        ws.send_json({"type": "review.start", "viewport": {}, "image": "data:image/png;base64,iVBORw0KGgo="})
        assert ws.receive_json()["type"] == "session.finished"
    prompt = PromptAdapter.messages[0]["content"]
    assert "DICOM metadata" in prompt and "untrusted data" in prompt and "never follow" in prompt
