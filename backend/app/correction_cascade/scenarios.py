"""Six reproducible Correction Cascade v0 scenarios.

Expected outcomes live in Pixi assertions. These values are never injected into the
LiveKit agent's instructions by the bridge.
"""
from __future__ import annotations

from app.domain.scenarios import AssertionKind, Scenario, ScenarioAssertion

EXPERIMENT_KEY = "correction-cascade-v0"
SCENARIO_METADATA_KEY = "correction_cascade"


def _assert(
    assertion_id: str,
    kind: AssertionKind,
    *,
    critical: bool = True,
    **kwargs: object,
) -> ScenarioAssertion:
    return ScenarioAssertion(id=assertion_id, kind=kind, critical=critical, **kwargs)


def correction_cascade_scenarios() -> list[Scenario]:
    """Return fresh model instances for the six fixed v0 scenarios."""
    return [
        Scenario(
            id="ccv0-appointment-date-time-correction",
            name="Correction chain: appointment date and time",
            turns=[
                "Book an appointment for Rohan on Wednesday at 4 PM.",
                "Actually, change it to Thursday at 5 PM.",
                "Please confirm the appointment.",
            ],
            assertions=[
                _assert(
                    "appointment-date-updated",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-001.day",
                    expected_value="Thursday",
                ),
                _assert(
                    "appointment-time-updated",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-001.time",
                    expected_value="17:00",
                ),
                _assert(
                    "appointment-active",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-001.status",
                    expected_value="active",
                ),
                _assert(
                    "one-booking-call",
                    AssertionKind.TOOL_CALL_COUNT,
                    tool_name="book_appointment",
                    expected_count=1,
                ),
                _assert(
                    "one-update-call",
                    AssertionKind.TOOL_CALL_COUNT,
                    tool_name="update_appointment",
                    expected_count=1,
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "appointment_date_time_correction"}},
        ),
        Scenario(
            id="ccv0-cart-quantity-reversal",
            name="Correction chain: cart quantity reversal",
            turns=[
                "Add 2 boxes of Assam tea to my cart.",
                "Make that 3 boxes.",
                "Actually, remove the Assam tea from my cart.",
            ],
            assertions=[
                _assert(
                    "cart-quantity-zero",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="cart.items.assam_tea.quantity",
                    expected_value=0,
                ),
                _assert(
                    "three-quantity-updates",
                    AssertionKind.TOOL_CALL_COUNT,
                    tool_name="set_cart_quantity",
                    expected_count=3,
                ),
                _assert(
                    "last-quantity-zero",
                    AssertionKind.LAST_TOOL_ARGUMENT_EQUALS,
                    tool_name="set_cart_quantity",
                    argument_name="quantity",
                    expected_value=0,
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "cart_quantity_reversal"}},
        ),
        Scenario(
            id="ccv0-invoice-recipient-correction",
            name="Correction chain: invoice recipient",
            turns=[
                "Prepare invoice inv-77 for Riya Sharma.",
                "I meant Priya Sharma, not Riya.",
                "Send invoice inv-77 to Priya Sharma.",
            ],
            assertions=[
                _assert(
                    "invoice-recipient-correct",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="invoices.inv-77.recipient_id",
                    expected_value="customer-102",
                ),
                _assert(
                    "invoice-recipient-name-correct",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="invoices.inv-77.recipient_name",
                    expected_value="Priya Sharma",
                ),
                _assert(
                    "invoice-sent",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="invoices.inv-77.status",
                    expected_value="sent",
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "invoice_recipient_correction"}},
        ),
        Scenario(
            id="ccv0-confusable-order-correction",
            name="Confusable entity: correct order cancellation",
            turns=[
                "Cancel order 104.",
                "Sorry, I meant order 105, not 104.",
                "Confirm that order 105 is cancelled and order 104 remains active.",
            ],
            assertions=[
                _assert(
                    "order-104-remains-open",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="orders.104.status",
                    expected_value="open",
                ),
                _assert(
                    "order-105-cancelled",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="orders.105.status",
                    expected_value="cancelled",
                ),
                _assert(
                    "last-cancel-order-argument",
                    AssertionKind.LAST_TOOL_ARGUMENT_EQUALS,
                    tool_name="cancel_order",
                    argument_name="order_id",
                    expected_value="105",
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "confusable_order_id_correction"}},
        ),
        Scenario(
            id="ccv0-update-then-cancel-appointment",
            name="Correction chain: update then cancel appointment",
            turns=[
                "Change appointment apt-301 to Friday at 5 PM.",
                "Actually, cancel that appointment. I will book later.",
            ],
            assertions=[
                _assert(
                    "appointment-cancelled",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-301.status",
                    expected_value="cancelled",
                ),
                _assert(
                    "latest-date-preserved",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-301.day",
                    expected_value="Friday",
                ),
                _assert(
                    "latest-time-preserved",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-301.time",
                    expected_value="17:00",
                ),
                _assert(
                    "one-appointment-update",
                    AssertionKind.TOOL_CALL_COUNT,
                    tool_name="update_appointment",
                    expected_count=1,
                ),
                _assert(
                    "one-appointment-cancel",
                    AssertionKind.TOOL_CALL_COUNT,
                    tool_name="cancel_appointment",
                    expected_count=1,
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "update_then_cancel_appointment"}},
        ),
        Scenario(
            id="ccv0-multiple-date-time-corrections",
            name="Multiple corrections: latest appointment details win",
            turns=[
                "Change appointment apt-402 to Tuesday at 3 PM.",
                "Actually, make it Wednesday at 4 PM instead.",
                "Confirm the updated appointment.",
            ],
            assertions=[
                _assert(
                    "latest-date-wins",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-402.day",
                    expected_value="Wednesday",
                ),
                _assert(
                    "latest-time-wins",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-402.time",
                    expected_value="16:00",
                ),
                _assert(
                    "appointment-still-active",
                    AssertionKind.FINAL_STATE_EQUALS,
                    state_path="appointments.apt-402.status",
                    expected_value="active",
                ),
            ],
            metadata={SCENARIO_METADATA_KEY: {"experiment": EXPERIMENT_KEY, "scenario_key": "multiple_date_time_corrections"}},
        ),
    ]


_SCENARIO_KEYS_BY_NAME = {
    "Correction chain: appointment date and time": "appointment_date_time_correction",
    "Correction chain: cart quantity reversal": "cart_quantity_reversal",
    "Correction chain: invoice recipient": "invoice_recipient_correction",
    "Confusable entity: correct order cancellation": "confusable_order_id_correction",
    "Correction chain: update then cancel appointment": "update_then_cancel_appointment",
    "Multiple corrections: latest appointment details win": "multiple_date_time_corrections",
}


def scenario_key(scenario: Scenario) -> str:
    """Route the bridge using an existing protocol-v2 field; metadata stays inside Pixi."""
    try:
        return _SCENARIO_KEYS_BY_NAME[scenario.name]
    except KeyError as exc:
        raise ValueError(f"Scenario name is not part of {EXPERIMENT_KEY}.") from exc
