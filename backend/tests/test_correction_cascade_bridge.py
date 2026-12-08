from __future__ import annotations

from contextlib import asynccontextmanager

import pytest
from fastapi import HTTPException

from app.correction_cascade.bridge_server import BridgeRequest, execute_protocol_v2
from app.correction_cascade.scenarios import correction_cascade_scenarios
from app.correction_cascade.tool_service import CorrectionToolService


class FakeTextSession:
    def __init__(self, service: CorrectionToolService) -> None:
        self.service = service

    async def run_text(self, user_input: str) -> str:
        if "Wednesday" in user_input:
            result = self.service.book_appointment("Rohan", "Wednesday", "4 PM")
            assert result["ok"]
            return "I booked apt-001 for Wednesday at 4 PM."
        if "Thursday" in user_input:
            result = self.service.update_appointment("apt-001", "Thursday", "5 PM")
            assert result["ok"]
            return "I updated the appointment to Thursday at 5 PM."
        return "Your appointment is confirmed for Thursday at 5 PM."


@asynccontextmanager
async def fake_session_factory(scenario_key: str, service: CorrectionToolService):
    assert scenario_key == "appointment_date_time_correction"
    yield FakeTextSession(service)


def _request_for(scenario) -> BridgeRequest:
    return BridgeRequest.model_validate({
        "protocol_version": 2,
        "scenario": scenario.model_dump(mode="json", exclude={"metadata"}),
        "experiment": {"variant": "baseline", "candidate": None},
    })


@pytest.mark.asyncio
async def test_protocol_v2_bridge_keeps_turns_in_one_session_and_returns_state_evidence(monkeypatch):
    monkeypatch.setenv("PIXI_LIVEKIT_AGENT_VERSION", "test-agent-build-immutable")
    monkeypatch.setenv("PIXI_LIVEKIT_LLM_MODEL", "test-model")
    scenario = correction_cascade_scenarios()[0]

    response = await execute_protocol_v2(
        _request_for(scenario),
        session_factory=fake_session_factory,
    )

    assert response["protocol_version"] == 2
    assert response["variant"] == "baseline"
    assert response["candidate_id"] is None
    assert response["agent_version"] == "test-agent-build-immutable"
    assert response["voice_trace"]["input_mode"] == "text"
    assert response["voice_trace"]["latency_basis"] == "text_input_to_completed_response"
    assert response["voice_trace"]["measured_turn_count"] == 3
    assert len(response["voice_trace"]["turns"]) == 3
    assert response["voice_trace"]["turns"][0]["tools"][0]["name"] == "book_appointment"
    assert response["voice_trace"]["turns"][1]["tools"][0]["name"] == "update_appointment"
    assert response["voice_trace"]["task_state"]["initial"]["appointments"] == {}
    final = response["voice_trace"]["task_state"]["final"]["appointments"]["apt-001"]
    assert final["day"] == "Thursday"
    assert final["time"] == "17:00"
    coverage = response["voice_trace"]["measurement_coverage"]
    assert coverage["stt_processing"] == "not_measured"
    assert coverage["barge_in"] == "not_measured"


@pytest.mark.asyncio
async def test_protocol_v2_bridge_rejects_candidate_until_staging_is_configured():
    scenario = correction_cascade_scenarios()[0]
    payload = {
        "protocol_version": 2,
        "scenario": scenario.model_dump(mode="json", exclude={"metadata"}),
        "experiment": {
            "variant": "candidate",
            "candidate": {
                "id": "candidate-01",
                "hypothesis": "Test a correction change.",
                "proposed_change": "A non-executable proposal only.",
            },
        },
    }
    request = BridgeRequest.model_validate(payload)
    with pytest.raises(HTTPException) as error:
        await execute_protocol_v2(request, session_factory=fake_session_factory)
    assert error.value.status_code == 409
