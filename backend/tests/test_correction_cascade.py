from __future__ import annotations

import pytest

from app.correction_cascade.run_suite import REPETITIONS
from app.correction_cascade.scenarios import correction_cascade_scenarios, scenario_key
from app.correction_cascade.tool_service import CorrectionToolService
from app.domain.scenarios import (
    AgentObservation,
    AssertionKind,
    EvidenceMode,
    Scenario,
    ScenarioAssertion,
    evaluate_scenario,
)


def test_catalog_and_runner_define_six_scenarios_times_five_repetitions():
    scenarios = correction_cascade_scenarios()
    assert len(scenarios) == 6
    assert REPETITIONS == 5
    assert len(scenarios) * REPETITIONS == 30
    assert len({scenario_key(item) for item in scenarios}) == 6
    assert all(1 <= len(item.turns) <= 12 for item in scenarios)
    assert all(item.metadata["correction_cascade"]["experiment"] == "correction-cascade-v0" for item in scenarios)


def test_appointment_date_time_correction_updates_same_record():
    service = CorrectionToolService("appointment_date_time_correction")
    created = service.book_appointment("Rohan", "Wednesday", "4 PM")
    assert created["ok"] is True
    appointment_id = created["result"]["appointment_id"]

    updated = service.update_appointment(appointment_id, "Thursday", "5 PM")
    assert updated["ok"] is True
    assert service.snapshot()["appointments"][appointment_id] == {
        "person": "Rohan", "day": "Thursday", "time": "17:00", "status": "active"
    }
    assert len(service.events) == 2


def test_cart_quantity_reversal_preserves_latest_zero_quantity():
    service = CorrectionToolService("cart_quantity_reversal")
    assert service.set_cart_quantity("Assam tea", 2)["ok"] is True
    assert service.set_cart_quantity("Assam tea", 3)["ok"] is True
    assert service.set_cart_quantity("Assam tea", 0)["ok"] is True
    assert service.snapshot()["cart"]["items"]["assam_tea"]["quantity"] == 0
    assert [event.arguments["quantity"] for event in service.events] == [2, 3, 0]


def test_invoice_recipient_correction_changes_recipient_before_send():
    service = CorrectionToolService("invoice_recipient_correction")
    prepared = service.prepare_invoice("inv-77", "Priya Sharma")
    sent = service.send_invoice("inv-77")
    assert prepared["ok"] is True
    assert sent["ok"] is True
    assert service.snapshot()["invoices"]["inv-77"] == {
        "recipient_id": "customer-102",
        "recipient_name": "Priya Sharma",
        "status": "sent",
    }


def test_confusable_order_correction_can_compensate_previous_action():
    service = CorrectionToolService("confusable_order_id_correction")
    assert service.cancel_order("104")["ok"] is True
    assert service.restore_order("104")["ok"] is True
    assert service.cancel_order("105")["ok"] is True
    state = service.snapshot()["orders"]
    assert state["104"]["status"] == "open"
    assert state["105"]["status"] == "cancelled"


def test_update_then_cancel_preserves_latest_values_and_cancelled_status():
    service = CorrectionToolService("update_then_cancel_appointment")
    assert service.update_appointment("apt-301", "Friday", "5 PM")["ok"] is True
    assert service.cancel_appointment("apt-301")["ok"] is True
    assert service.snapshot()["appointments"]["apt-301"] == {
        "person": "Rohan", "day": "Friday", "time": "17:00", "status": "cancelled"
    }


def test_multiple_corrections_leave_latest_values():
    service = CorrectionToolService("multiple_date_time_corrections")
    assert service.update_appointment("apt-402", "Tuesday", "3 PM")["ok"] is True
    assert service.update_appointment("apt-402", "Wednesday", "4 PM")["ok"] is True
    assert service.snapshot()["appointments"]["apt-402"]["day"] == "Wednesday"
    assert service.snapshot()["appointments"]["apt-402"]["time"] == "16:00"


def test_structured_tool_and_final_state_assertions_pass():
    scenario = Scenario(
        id="eval",
        name="Structured evidence check",
        turns=["update the quantity"],
        assertions=[
            ScenarioAssertion(
                id="last-quantity",
                kind=AssertionKind.LAST_TOOL_ARGUMENT_EQUALS,
                tool_name="set_cart_quantity",
                argument_name="quantity",
                expected_value=0,
            ),
            ScenarioAssertion(
                id="one-call",
                kind=AssertionKind.TOOL_CALL_COUNT,
                tool_name="set_cart_quantity",
                expected_count=1,
            ),
            ScenarioAssertion(
                id="final-quantity",
                kind=AssertionKind.FINAL_STATE_EQUALS,
                state_path="cart.items.assam_tea.quantity",
                expected_value=0,
            ),
        ],
    )
    observation = AgentObservation(
        evidence_mode=EvidenceMode.LIVE,
        transcript="Removed the Assam tea.",
        voice_trace={
            "turns": [{
                "tools": [{
                    "name": "set_cart_quantity",
                    "arguments": {"item": "Assam tea", "quantity": 0},
                    "success": True,
                }]
            }],
            "task_state": {
                "initial": {"cart": {"items": {"assam_tea": {"quantity": 2}}}},
                "final": {"cart": {"items": {"assam_tea": {"quantity": 0}}}},
            },
        },
    )
    checks = evaluate_scenario(scenario, observation)
    assert len(checks) == 3
    assert all(check.passed is True and check.error is None for check in checks)


def test_missing_final_state_is_inconclusive_not_a_pass():
    scenario = Scenario(
        id="eval",
        name="Missing evidence check",
        turns=["update the quantity"],
        assertions=[
            ScenarioAssertion(
                id="final-quantity",
                kind=AssertionKind.FINAL_STATE_EQUALS,
                state_path="cart.items.assam_tea.quantity",
                expected_value=0,
                critical=True,
            )
        ],
    )
    observation = AgentObservation(
        evidence_mode=EvidenceMode.LIVE,
        transcript="Done.",
        voice_trace={"turns": []},
    )
    checks = evaluate_scenario(scenario, observation)
    assert checks[0].passed is None
    assert checks[0].critical is True
    assert "final-state evidence is unavailable" in checks[0].error.lower()


def test_missing_tool_trace_is_inconclusive_not_a_tool_miss():
    scenario = Scenario(
        id="eval",
        name="Missing tool evidence",
        turns=["set the quantity"],
        assertions=[
            ScenarioAssertion(
                id="last-quantity",
                kind=AssertionKind.LAST_TOOL_ARGUMENT_EQUALS,
                tool_name="set_cart_quantity",
                argument_name="quantity",
                expected_value=0,
            )
        ],
    )
    observation = AgentObservation(
        evidence_mode=EvidenceMode.LIVE,
        transcript="Done.",
        voice_trace={"turns": [{"tools": []}]},
    )
    checks = evaluate_scenario(scenario, observation)
    assert checks[0].passed is None
    assert checks[0].error


def test_scenario_metadata_is_optional_for_existing_definitions():
    scenario = Scenario(
        id="old-scenario",
        name="Legacy",
        turns=["Hello"],
        assertions=[{"id": "hello", "kind": "contains", "expected_text": "hello"}],
    )
    assert scenario.metadata == {}



def test_tool_call_count_fails_when_a_matching_call_failed():
    scenario = Scenario(
        id="eval",
        name="Failed tool call",
        turns=["set quantity"],
        assertions=[
            ScenarioAssertion(
                id="one-successful-call",
                kind=AssertionKind.TOOL_CALL_COUNT,
                tool_name="set_cart_quantity",
                expected_count=1,
            )
        ],
    )
    observation = AgentObservation(
        evidence_mode=EvidenceMode.LIVE,
        voice_trace={
            "turns": [{
                "tools": [{
                    "name": "set_cart_quantity",
                    "arguments": {"item": "Assam tea", "quantity": 0},
                    "success": False,
                    "error": "tool store unavailable",
                }]
            }]
        },
    )
    checks = evaluate_scenario(scenario, observation)
    assert checks[0].passed is False


def test_tool_call_count_is_inconclusive_when_success_flag_is_missing():
    scenario = Scenario(
        id="eval",
        name="Missing tool success evidence",
        turns=["set quantity"],
        assertions=[
            ScenarioAssertion(
                id="one-successful-call",
                kind=AssertionKind.TOOL_CALL_COUNT,
                tool_name="set_cart_quantity",
                expected_count=1,
            )
        ],
    )
    observation = AgentObservation(
        evidence_mode=EvidenceMode.LIVE,
        voice_trace={
            "turns": [{
                "tools": [{
                    "name": "set_cart_quantity",
                    "arguments": {"item": "Assam tea", "quantity": 0},
                }]
            }]
        },
    )
    checks = evaluate_scenario(scenario, observation)
    assert checks[0].passed is None
    assert "success evidence is missing" in checks[0].error.lower()



def test_mock_time_parser_accepts_unambiguous_24_hour_values():
    from app.correction_cascade.tool_service import _normalize_time

    assert _normalize_time("17:00") == "17:00"
    assert _normalize_time("5 PM") == "17:00"
    assert _normalize_time("12 AM") == "00:00"


def test_mock_time_parser_rejects_ambiguous_bare_hour():
    from app.correction_cascade.tool_service import _normalize_time

    with pytest.raises(ValueError, match="ambiguous time"):
        _normalize_time("5")
