"""LiveKit Agents text-session wrapper for Correction Cascade v0.

The wrapper uses LiveKit's AgentSession.run(user_input=..., input_modality="text")
testing interface. It intentionally does not create a WebRTC room or claim audio
latency, STT, TTS, VAD, or interruption measurements.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import json
import os
from typing import Any

from app.correction_cascade.tool_service import CorrectionToolService


SYSTEM_INSTRUCTIONS = """
You are an assistant operating a fictional staging system for a controlled evaluation.
Use the available tools to carry out the user's requested state changes. The tool
descriptions define which actions are available.

When the user corrects a name, date, time, quantity, or identifier, treat the latest
correction as authoritative. If you already executed an action using the old value,
reconcile the state using an available compensating tool before acting on the corrected
value. Do not claim a change succeeded unless the tool returned ok=true. Never invent
record IDs or tool results; use IDs returned by tools or explicitly supplied by the user.
If a required identifier is missing, ask a concise question. Keep responses concise.

This is a fictional staging environment. Never imply that a real booking, invoice,
cart, or order has been changed.
""".strip()


def _json_result(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _build_agent(service: CorrectionToolService):
    """Create a LiveKit Agent with only the tools needed by the selected scenario."""
    try:
        from livekit.agents import Agent, RunContext
        from livekit.agents.llm import function_tool
    except ImportError as exc:  # pragma: no cover - exercised only when optional extra is absent
        raise RuntimeError(
            'LiveKit is not installed. Run: pip install -e ".[dev,livekit]" from backend/.'
        ) from exc

    async def book_appointment(context: RunContext, person: str, day: str, time: str) -> str:
        """Book an appointment. Use a weekday name and a time such as 5 PM."""
        del context
        return _json_result(service.book_appointment(person, day, time))

    async def update_appointment(
        context: RunContext, appointment_id: str, day: str, time: str
    ) -> str:
        """Change an existing appointment's weekday and time."""
        del context
        return _json_result(service.update_appointment(appointment_id, day, time))

    async def cancel_appointment(context: RunContext, appointment_id: str) -> str:
        """Cancel an existing appointment."""
        del context
        return _json_result(service.cancel_appointment(appointment_id))

    async def set_cart_quantity(context: RunContext, item: str, quantity: int) -> str:
        """Set the exact quantity of an item in the cart; use zero to remove it."""
        del context
        return _json_result(service.set_cart_quantity(item, quantity))

    async def prepare_invoice(
        context: RunContext, invoice_id: str, recipient_name: str
    ) -> str:
        """Set the recipient on a draft invoice using the recipient's full name."""
        del context
        return _json_result(service.prepare_invoice(invoice_id, recipient_name))

    async def send_invoice(context: RunContext, invoice_id: str) -> str:
        """Send a prepared invoice."""
        del context
        return _json_result(service.send_invoice(invoice_id))

    async def cancel_order(context: RunContext, order_id: str) -> str:
        """Cancel an order by its exact order identifier."""
        del context
        return _json_result(service.cancel_order(order_id))

    async def restore_order(context: RunContext, order_id: str) -> str:
        """Restore a mistakenly cancelled order to open status."""
        del context
        return _json_result(service.restore_order(order_id))

    functions = {
        "book_appointment": book_appointment,
        "update_appointment": update_appointment,
        "cancel_appointment": cancel_appointment,
        "set_cart_quantity": set_cart_quantity,
        "prepare_invoice": prepare_invoice,
        "send_invoice": send_invoice,
        "cancel_order": cancel_order,
        "restore_order": restore_order,
    }
    tools = [function_tool(functions[name]) for name in service.available_tools()]
    return Agent(instructions=SYSTEM_INSTRUCTIONS, tools=tools)


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            else:
                text = getattr(item, "text", None)
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


class LiveKitTextSession:
    """Small adapter exposing completed assistant text from LiveKit RunResult events."""

    def __init__(self, session: Any) -> None:
        self.session = session

    async def run_text(self, user_input: str) -> str:
        result = await self.session.run(user_input=user_input, input_modality="text")
        outputs: list[str] = []
        for event in result.events:
            if getattr(event, "type", None) != "message":
                continue
            message = getattr(event, "item", None)
            role = getattr(message, "role", None)
            role_value = getattr(role, "value", role)
            if str(role_value).lower() != "assistant":
                continue
            text = _message_text(getattr(message, "content", None))
            if text:
                outputs.append(text)
        return "\n".join(outputs).strip()


@asynccontextmanager
async def open_livekit_text_session(
    scenario_key: str,
    tool_service: CorrectionToolService,
) -> AsyncIterator[LiveKitTextSession]:
    """Open one LiveKit AgentSession for one complete multi-turn scenario."""
    del scenario_key  # scenario routing is applied by the isolated tool service
    try:
        from livekit.agents import AgentSession, inference
    except ImportError as exc:  # pragma: no cover - optional runtime dependency
        raise RuntimeError(
            'LiveKit is not installed. Run: pip install -e ".[dev,livekit]" from backend/.'
        ) from exc

    model = os.getenv("PIXI_LIVEKIT_LLM_MODEL", "").strip()
    if not model:
        raise RuntimeError("PIXI_LIVEKIT_LLM_MODEL must name a LiveKit Inference LLM model.")
    agent = _build_agent(tool_service)
    session = AgentSession(llm=inference.LLM(model), stt=None, vad=None, tts=None)
    async with session:
        await session.start(agent)
        yield LiveKitTextSession(session)
