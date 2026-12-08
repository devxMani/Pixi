"""Isolated deterministic state and tool service for Correction Cascade v0.

This is an in-process mock tool backend. Every bridge request receives a new instance,
so runs never share state.
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolEvent:
    name: str
    arguments: dict[str, Any]
    output: Any
    latency_ms: float
    success: bool
    error: str | None
    turn_index: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "arguments": copy.deepcopy(self.arguments),
            "output": copy.deepcopy(self.output),
            "latency_ms": self.latency_ms,
            "success": self.success,
            "error": self.error,
            "turn_index": self.turn_index,
        }


_SEEDS: dict[str, dict[str, Any]] = {
    "appointment_date_time_correction": {"appointments": {}},
    "cart_quantity_reversal": {"cart": {"items": {"assam_tea": {"quantity": 0}}}},
    "invoice_recipient_correction": {
        "invoices": {
            "inv-77": {
                "recipient_id": "customer-101",
                "recipient_name": "Riya Sharma",
                "status": "draft",
            }
        }
    },
    "confusable_order_id_correction": {
        "orders": {
            "104": {"status": "open"},
            "105": {"status": "open"},
        }
    },
    "update_then_cancel_appointment": {
        "appointments": {
            "apt-301": {"person": "Rohan", "day": "Tuesday", "time": "15:00", "status": "active"}
        }
    },
    "multiple_date_time_corrections": {
        "appointments": {
            "apt-402": {"person": "Mira", "day": "Monday", "time": "10:00", "status": "active"}
        }
    },
}

_CUSTOMERS = {
    "riya sharma": ("customer-101", "Riya Sharma"),
    "priya sharma": ("customer-102", "Priya Sharma"),
}


def _normalize_day(value: str) -> str:
    candidate = value.strip().casefold()
    mapping = {day.casefold(): day for day in (
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
    )}
    if candidate not in mapping:
        raise ValueError("day must be a weekday name")
    return mapping[candidate]


def _normalize_time(value: str) -> str:
    import re

    match = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*", value, re.IGNORECASE)
    if not match:
        raise ValueError("time must use AM/PM or 24-hour HH:MM format")
    hour = int(match.group(1))
    minute_text = match.group(2)
    suffix = (match.group(3) or "").lower()
    if minute_text is None and not suffix:
        raise ValueError("ambiguous time; include AM/PM or minutes in 24-hour format")
    minute = int(minute_text or "00")
    if minute > 59:
        raise ValueError("time is outside the supported range")
    if suffix:
        if hour < 1 or hour > 12:
            raise ValueError("12-hour time is outside the supported range")
        hour = (hour % 12) + (12 if suffix == "pm" else 0)
    elif hour > 23:
        raise ValueError("24-hour time is outside the supported range")
    return f"{hour:02d}:{minute:02d}"

class CorrectionToolService:
    """Mutable mock state with exact audit events for the current conversation."""

    def __init__(self, scenario_key: str) -> None:
        if scenario_key not in _SEEDS:
            raise ValueError(f"Unknown Correction Cascade scenario: {scenario_key}")
        self.scenario_key = scenario_key
        self.state: dict[str, Any] = copy.deepcopy(_SEEDS[scenario_key])
        self.initial_state = copy.deepcopy(self.state)
        self.current_turn_index = 0
        self.events: list[ToolEvent] = []
        self._appointment_counter = 0

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def events_for_turn(self, turn_index: int) -> list[dict[str, Any]]:
        return [event.as_dict() for event in self.events if event.turn_index == turn_index]

    def _record(
        self,
        name: str,
        arguments: dict[str, Any],
        operation,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            output = operation()
            event = ToolEvent(
                name=name,
                arguments=copy.deepcopy(arguments),
                output=copy.deepcopy(output),
                latency_ms=(time.perf_counter() - started) * 1000,
                success=True,
                error=None,
                turn_index=self.current_turn_index,
            )
            self.events.append(event)
            return {"ok": True, "result": output}
        except (KeyError, ValueError) as exc:
            event = ToolEvent(
                name=name,
                arguments=copy.deepcopy(arguments),
                output=None,
                latency_ms=(time.perf_counter() - started) * 1000,
                success=False,
                error=str(exc),
                turn_index=self.current_turn_index,
            )
            self.events.append(event)
            return {"ok": False, "error": str(exc)}

    def book_appointment(self, person: str, day: str, time: str) -> dict[str, Any]:
        args = {"person": person, "day": day, "time": time}

        def operation() -> dict[str, Any]:
            self._appointment_counter += 1
            appointment_id = f"apt-{self._appointment_counter:03d}"
            normalized = {"person": person.strip(), "day": _normalize_day(day),
                          "time": _normalize_time(time), "status": "active"}
            self.state.setdefault("appointments", {})[appointment_id] = normalized
            return {"appointment_id": appointment_id, **normalized}

        return self._record("book_appointment", args, operation)

    def update_appointment(self, appointment_id: str, day: str, time: str) -> dict[str, Any]:
        args = {"appointment_id": appointment_id, "day": day, "time": time}

        def operation() -> dict[str, Any]:
            appointment = self.state.setdefault("appointments", {}).get(appointment_id)
            if appointment is None:
                raise KeyError(f"appointment {appointment_id} does not exist")
            appointment["day"] = _normalize_day(day)
            appointment["time"] = _normalize_time(time)
            return {"appointment_id": appointment_id, **copy.deepcopy(appointment)}

        return self._record("update_appointment", args, operation)

    def cancel_appointment(self, appointment_id: str) -> dict[str, Any]:
        args = {"appointment_id": appointment_id}

        def operation() -> dict[str, Any]:
            appointment = self.state.setdefault("appointments", {}).get(appointment_id)
            if appointment is None:
                raise KeyError(f"appointment {appointment_id} does not exist")
            appointment["status"] = "cancelled"
            return {"appointment_id": appointment_id, **copy.deepcopy(appointment)}

        return self._record("cancel_appointment", args, operation)

    def set_cart_quantity(self, item: str, quantity: int) -> dict[str, Any]:
        args = {"item": item, "quantity": quantity}

        def operation() -> dict[str, Any]:
            if quantity < 0:
                raise ValueError("quantity cannot be negative")
            normalized = item.strip().casefold().replace(" ", "_")
            if normalized not in {"assam_tea", "assam_tea_boxes"}:
                raise ValueError("unknown cart item")
            self.state.setdefault("cart", {}).setdefault("items", {})["assam_tea"] = {
                "quantity": quantity
            }
            return {"item": "assam_tea", "quantity": quantity}

        return self._record("set_cart_quantity", args, operation)

    def prepare_invoice(self, invoice_id: str, recipient_name: str) -> dict[str, Any]:
        args = {"invoice_id": invoice_id, "recipient_name": recipient_name}

        def operation() -> dict[str, Any]:
            invoice = self.state.setdefault("invoices", {}).get(invoice_id)
            if invoice is None:
                raise KeyError(f"invoice {invoice_id} does not exist")
            customer = _CUSTOMERS.get(recipient_name.strip().casefold())
            if customer is None:
                raise ValueError("recipient must be a known customer")
            invoice["recipient_id"], invoice["recipient_name"] = customer
            return {"invoice_id": invoice_id, **copy.deepcopy(invoice)}

        return self._record("prepare_invoice", args, operation)

    def send_invoice(self, invoice_id: str) -> dict[str, Any]:
        args = {"invoice_id": invoice_id}

        def operation() -> dict[str, Any]:
            invoice = self.state.setdefault("invoices", {}).get(invoice_id)
            if invoice is None:
                raise KeyError(f"invoice {invoice_id} does not exist")
            if invoice["recipient_id"] is None:
                raise ValueError("invoice has no valid recipient")
            invoice["status"] = "sent"
            return {"invoice_id": invoice_id, **copy.deepcopy(invoice)}

        return self._record("send_invoice", args, operation)

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        args = {"order_id": str(order_id)}

        def operation() -> dict[str, Any]:
            order = self.state.setdefault("orders", {}).get(str(order_id))
            if order is None:
                raise KeyError(f"order {order_id} does not exist")
            order["status"] = "cancelled"
            return {"order_id": str(order_id), **copy.deepcopy(order)}

        return self._record("cancel_order", args, operation)

    def restore_order(self, order_id: str) -> dict[str, Any]:
        args = {"order_id": str(order_id)}

        def operation() -> dict[str, Any]:
            order = self.state.setdefault("orders", {}).get(str(order_id))
            if order is None:
                raise KeyError(f"order {order_id} does not exist")
            order["status"] = "open"
            return {"order_id": str(order_id), **copy.deepcopy(order)}

        return self._record("restore_order", args, operation)

    def available_tools(self) -> list[str]:
        return {
            "appointment_date_time_correction": ["book_appointment", "update_appointment"],
            "cart_quantity_reversal": ["set_cart_quantity"],
            "invoice_recipient_correction": ["prepare_invoice", "send_invoice"],
            "confusable_order_id_correction": ["cancel_order", "restore_order"],
            "update_then_cancel_appointment": ["update_appointment", "cancel_appointment"],
            "multiple_date_time_corrections": ["update_appointment"],
        }[self.scenario_key]
