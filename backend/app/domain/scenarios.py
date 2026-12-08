"""Scenario and observation contracts for evidence-backed agent evaluations."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.domain.evaluation import CheckResult


class EvidenceMode(StrEnum):
    SIMULATED = "simulated"
    LIVE = "live"


class RunVariant(StrEnum):
    SIMULATED = "simulated"
    BASELINE = "baseline"
    CANDIDATE = "candidate"


class AssertionKind(StrEnum):
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    MAX_LATENCY_MS = "max_latency_ms"
    TOOL_CALLED = "tool_called"
    TOOL_NOT_CALLED = "tool_not_called"
    LAST_TOOL_ARGUMENT_EQUALS = "last_tool_argument_equals"
    TOOL_CALL_COUNT = "tool_call_count"
    FINAL_STATE_EQUALS = "final_state_equals"


class ScenarioAssertion(BaseModel):
    id: str = Field(min_length=1)
    kind: AssertionKind
    expected_text: str | None = None
    threshold_ms: float | None = Field(default=None, ge=0)
    tool_name: str | None = None
    argument_name: str | None = None
    state_path: str | None = None
    expected_value: Any = None
    expected_count: int | None = Field(default=None, ge=0)
    critical: bool = False

    @model_validator(mode="after")
    def validate_required_argument(self) -> ScenarioAssertion:
        if (
            self.kind in (AssertionKind.CONTAINS, AssertionKind.NOT_CONTAINS)
            and (not self.expected_text or not self.expected_text.strip())
        ):
            raise ValueError("expected_text is required for text assertions")
        if self.kind == AssertionKind.MAX_LATENCY_MS and self.threshold_ms is None:
            raise ValueError("threshold_ms is required for latency assertions")
        if (
            self.kind in (AssertionKind.TOOL_CALLED, AssertionKind.TOOL_NOT_CALLED)
            and (not self.tool_name or not self.tool_name.strip())
        ):
            raise ValueError("tool_name is required for tool assertions")
        if (
            self.kind == AssertionKind.LAST_TOOL_ARGUMENT_EQUALS
            and (not self.tool_name or not self.argument_name or self.expected_value is None)
        ):
            raise ValueError(
                "tool_name, argument_name, and expected_value are required "
                "for last_tool_argument_equals"
            )
        if (
            self.kind == AssertionKind.TOOL_CALL_COUNT
            and (not self.tool_name or self.expected_count is None)
        ):
            raise ValueError("tool_name and expected_count are required for tool_call_count")
        if (
            self.kind == AssertionKind.FINAL_STATE_EQUALS
            and (not self.state_path or self.expected_value is None)
        ):
            raise ValueError("state_path and expected_value are required for final_state_equals")
        return self


class Scenario(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    turns: list[str] = Field(min_length=1)
    assertions: list[ScenarioAssertion] = Field(min_length=1)
    # Optional metadata is for experiment routing/versioning; it is not passed to the agent.
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentObservation(BaseModel):
    """Sanitized evidence returned by an adapter; raw audio is intentionally absent."""

    transcript: str = ""
    latency_ms: float | None = Field(default=None, ge=0)
    tools_called: list[str] = Field(default_factory=list)
    error: str | None = None
    evidence_mode: EvidenceMode = EvidenceMode.SIMULATED
    provider: str | None = None
    model: str | None = None
    agent_version: str | None = None
    variant: RunVariant = RunVariant.SIMULATED
    candidate_id: str | None = None
    voice_trace: dict[str, Any] | None = None


class ScenarioStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class ScenarioResult:
    scenario_id: str
    adapter_name: str
    evidence_mode: EvidenceMode
    status: ScenarioStatus
    checks: tuple[CheckResult, ...]
    observation: AgentObservation


def _read_path(value: Any, path: str) -> tuple[bool, Any]:
    """Read a dot-separated path through dictionaries (numeric list indexes also work)."""
    current = value
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return False, None
    return True, current


def _trace_tools(voice_trace: dict[str, Any]) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for turn in voice_trace.get("turns", []):
        if isinstance(turn, dict):
            turn_tools = turn.get("tools", [])
            if isinstance(turn_tools, list):
                tools.extend(item for item in turn_tools if isinstance(item, dict))
    return tools


def evaluate_scenario(scenario: Scenario, observation: AgentObservation) -> tuple[CheckResult, ...]:
    """Evaluate transcript, latency, tool-call and structured final-state evidence."""
    if observation.error:
        return tuple(
            CheckResult(
                name=assertion.id,
                passed=None,
                critical=assertion.critical,
                error=observation.error,
            )
            for assertion in scenario.assertions
        )

    transcript = observation.transcript.casefold()
    called_tools = set(observation.tools_called)
    voice_trace = observation.voice_trace or {}
    task_state = voice_trace.get("task_state")
    trace_tools = _trace_tools(voice_trace)
    results: list[CheckResult] = []

    for assertion in scenario.assertions:
        passed: bool | None
        error: str | None = None

        if assertion.kind == AssertionKind.CONTAINS:
            passed = assertion.expected_text.casefold() in transcript
        elif assertion.kind == AssertionKind.NOT_CONTAINS:
            passed = assertion.expected_text.casefold() not in transcript
        elif assertion.kind == AssertionKind.MAX_LATENCY_MS:
            if observation.latency_ms is None:
                passed = None
                error = "Latency evidence is unavailable."
            else:
                passed = observation.latency_ms <= assertion.threshold_ms
        elif assertion.kind == AssertionKind.TOOL_CALLED:
            passed = assertion.tool_name in called_tools
        elif assertion.kind == AssertionKind.TOOL_NOT_CALLED:
            passed = assertion.tool_name not in called_tools
        elif assertion.kind == AssertionKind.LAST_TOOL_ARGUMENT_EQUALS:
            matching = [
                item for item in trace_tools
                if item.get("name") == assertion.tool_name
                and isinstance(item.get("arguments"), dict)
            ]
            if not matching:
                passed = None
                error = f"No structured call evidence was recorded for {assertion.tool_name}."
            else:
                passed = matching[-1]["arguments"].get(assertion.argument_name) == assertion.expected_value
        elif assertion.kind == AssertionKind.TOOL_CALL_COUNT:
            if not voice_trace or "turns" not in voice_trace:
                passed = None
                error = "Structured per-turn tool evidence is unavailable."
            else:
                matching = [item for item in trace_tools if item.get("name") == assertion.tool_name]
                if any(not isinstance(item.get("success"), bool) for item in matching):
                    passed = None
                    error = f"Tool success evidence is missing for {assertion.tool_name}."
                else:
                    passed = (
                        len(matching) == assertion.expected_count
                        and all(item["success"] for item in matching)
                    )
        elif assertion.kind == AssertionKind.FINAL_STATE_EQUALS:
            if not isinstance(task_state, dict) or not isinstance(task_state.get("final"), dict):
                passed = None
                error = "Structured final-state evidence is unavailable."
            else:
                found, actual = _read_path(task_state["final"], assertion.state_path)
                if not found:
                    passed = None
                    error = f"Final-state path is missing: {assertion.state_path}."
                else:
                    passed = actual == assertion.expected_value
        else:  # pragma: no cover - exhaustive guard for future enum additions
            passed = None
            error = f"Unsupported assertion kind: {assertion.kind}"

        results.append(
            CheckResult(
                name=assertion.id,
                passed=passed,
                critical=assertion.critical,
                error=error,
            )
        )
    return tuple(results)
