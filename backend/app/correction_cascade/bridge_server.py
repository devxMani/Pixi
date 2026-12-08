"""Local-only HTTP JSON bridge for LiveKit scripted-text evaluations.

Run from backend/ with:
    uvicorn app.correction_cascade.bridge_server:app --host 127.0.0.1 --port 8765

This implements the existing Pixi protocol-v2 response envelope. It is not an
audio-input, VAD, TTS, or barge-in benchmark.
"""
from __future__ import annotations

import ipaddress
import json
import os
import time
from contextlib import AbstractAsyncContextManager
from typing import Any, Callable, Literal, Protocol

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.correction_cascade.livekit_runtime import open_livekit_text_session
from app.correction_cascade.scenarios import scenario_key
from app.correction_cascade.tool_service import CorrectionToolService
from app.domain.scenarios import Scenario


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant: Literal["baseline", "candidate"]
    candidate: dict[str, Any] | None


class BridgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: Literal[2]
    scenario: Scenario
    experiment: ExperimentRequest


class TextSession(Protocol):
    async def run_text(self, user_input: str) -> str: ...


SessionFactory = Callable[[str, CorrectionToolService], AbstractAsyncContextManager[TextSession]]


def require_loopback(request: Request) -> None:
    host = request.client.host if request.client else ""
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = host.lower() == "localhost"
    if not is_loopback:
        raise HTTPException(status_code=403, detail="Correction Cascade bridge accepts loopback clients only.")


async def execute_protocol_v2(
    payload: BridgeRequest,
    *,
    session_factory: SessionFactory = open_livekit_text_session,
) -> dict[str, Any]:
    if payload.experiment.variant != "baseline" or payload.experiment.candidate is not None:
        raise HTTPException(
            status_code=409,
            detail="Correction Cascade v0 supports baseline runs only; candidate staging is not configured.",
        )

    try:
        key = scenario_key(payload.scenario)
        tool_service = CorrectionToolService(key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    agent_version = os.getenv("PIXI_LIVEKIT_AGENT_VERSION", "").strip()
    model = os.getenv("PIXI_LIVEKIT_LLM_MODEL", "").strip()
    if not agent_version:
        raise HTTPException(
            status_code=503,
            detail="PIXI_LIVEKIT_AGENT_VERSION must identify the immutable agent/config build.",
        )
    if not model:
        raise HTTPException(status_code=503, detail="PIXI_LIVEKIT_LLM_MODEL is not configured.")

    scenario_started = time.perf_counter()
    trace_turns: list[dict[str, Any]] = []
    transcript_parts: list[str] = []

    try:
        async with session_factory(key, tool_service) as session:
            for turn_index, user_input in enumerate(payload.scenario.turns):
                tool_service.current_turn_index = turn_index
                turn_started = time.perf_counter()
                assistant_output = await session.run_text(user_input)
                turn_elapsed_ms = (time.perf_counter() - turn_started) * 1000
                transcript_parts.append(assistant_output)

                turn_tools = []
                for event in tool_service.events_for_turn(turn_index):
                    # turn_index is implicit from the enclosing turns[] array. Keep each
                    # tool object aligned with the strict protocol-v2 tool schema.
                    turn_tools.append({
                        "name": event["name"],
                        "arguments": event["arguments"],
                        "output": json.dumps(event["output"], ensure_ascii=False) if event["output"] is not None else None,
                        "latency_ms": event["latency_ms"],
                        "success": event["success"],
                        "error": event["error"],
                    })

                trace_turns.append({
                    "user_input": user_input,
                    "assistant_output": assistant_output,
                    "tools": turn_tools,
                    "latency": {
                        "stt_processing_ms": None,
                        "eot_latency_ms": None,
                        "llm_ttft_ms": None,
                        "tts_ttfb_ms": None,
                        "e2e_ms": turn_elapsed_ms,
                    },
                    "interruption": {
                        "interrupted": False,
                        "overlapping_speech": False,
                        "false_interruption": False,
                        "detection_delay_ms": None,
                        "agent_speech_duration_ms": None,
                        "recovered": False,
                    },
                    "interrupted": False,
                    "status": "completed",
                    "error": None,
                })
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - provider failures are returned as non-2xx/inconclusive
        raise HTTPException(
            status_code=502,
            detail=f"LiveKit scenario execution failed ({type(exc).__name__}).",
        ) from exc

    scenario_elapsed_ms = (time.perf_counter() - scenario_started) * 1000
    task_state = {
        "schema_version": "correction-cascade.v0",
        "initial": tool_service.initial_state,
        "final": tool_service.snapshot(),
        "tool_events": [event.as_dict() for event in tool_service.events],
    }
    return {
        "protocol_version": 2,
        "status": "completed",
        "transcript": "\n".join(part for part in transcript_parts if part).strip(),
        "latency_ms": scenario_elapsed_ms,
        "tools_called": [event.name for event in tool_service.events],
        "provider": "livekit",
        "model": model,
        "agent_version": agent_version,
        "variant": "baseline",
        "candidate_id": None,
        "voice_trace": {
            "status": "completed",
            "error": None,
            "input_mode": "text",
            "latency_basis": "text_input_to_completed_response",
            "agent_version": agent_version,
            "candidate_id": None,
            "measured_turn_count": len(trace_turns),
            "scenario_elapsed_ms": scenario_elapsed_ms,
            "turns": trace_turns,
            "task_state": task_state,
            "measurement_coverage": {
                "input_mode": "scripted_text",
                "stt_processing": "not_measured",
                "endpointing": "not_measured",
                "llm_ttft": "not_measured",
                "tts_ttfb": "not_measured",
                "barge_in": "not_measured",
                "interruption_recovery": "not_measured",
            },
        },
    }


app = FastAPI(
    title="Pixi Correction Cascade LiveKit Bridge",
    version="0.1.0",
    description="Loopback-only protocol-v2 bridge for scripted-text LiveKit evaluations.",
)


@app.post("/evaluate")
async def evaluate(payload: BridgeRequest, request: Request) -> dict[str, Any]:
    require_loopback(request)
    return await execute_protocol_v2(payload)
