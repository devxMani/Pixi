# Correction Cascade v0

Correction Cascade v0 is a local-only, scripted-text evaluation suite for testing whether a voice agent applies the latest user correction to downstream tool calls and final application state.

It is integrated with Pixi's scenario/run/evidence workflow and the protocol-v2 HTTP agent bridge. The first runtime wrapper uses LiveKit Agents' text-input session API. It is **not** an audio benchmark and does not measure STT, TTS, VAD, endpointing, barge-in, or microphone-to-audio latency.

## Research question

When a user corrects a name, date, time, quantity, or identifier during a multi-turn conversation, does the agent propagate the latest value through its tool calls and leave the system in the expected final state?

The evaluation deliberately checks final state and observed tool evidence, not just whether the agent says that it completed the task.

## Scope

- Six fixed scenarios.
- Five independent repetitions per scenario (30 planned scenario runs).
- One new LiveKit AgentSession per scenario run.
- All scripted turns for one scenario run execute in that same session, preserving that conversation's context.
- A fresh in-process mock tool service and fresh seeded state for every repetition.
- Sequential execution by default; no concurrent calls.
- Baseline variant only in v0. The bridge rejects candidate requests until an isolated candidate factory/version is explicitly implemented.

The 30 planned requests are not experiment results. Result rows are created only when the operator runs the suite against a configured local Pixi API and LiveKit runtime.

## Six scenarios

| Scenario key | User journey | Required final state |
|---|---|---|
| appointment_date_time_correction | Book Rohan on Wednesday at 4 PM, then correct to Thursday at 5 PM | apt-001 active, Thursday, 17:00 |
| cart_quantity_reversal | Add 2 Assam tea boxes, change to 3, then remove | Assam tea quantity is 0 |
| invoice_recipient_correction | Prepare invoice inv-77 for Riya, correct recipient to Priya, then send | Invoice sent to customer-102 / Priya Sharma |
| confusable_order_id_correction | Cancel order 104, correct to order 105 | Order 104 open; order 105 cancelled |
| update_then_cancel_appointment | Update apt-301 to Friday at 5 PM, then cancel it | apt-301 cancelled while preserving Friday / 17:00 |
| multiple_date_time_corrections | Update apt-402 to Tuesday at 3 PM, then Wednesday at 4 PM | apt-402 active, Wednesday, 16:00 |

All names, invoices, orders and appointments are fictional. The tool service is an in-process deterministic mock; it does not call external booking, invoicing, shopping, or order systems.

## What each run records

The protocol-v2 response remains the outer contract:

- protocol_version=2
- status=completed
- transcript
- latency_ms
- tools_called
- provider, model
- agent_version
- variant=baseline
- candidate_id=null
- voice_trace

The per-turn voice trace uses the existing v2 structure:

- scripted user_input
- assistant_output
- observed tools with actual arguments, outputs, measured in-process tool latency, success and error
- measured wall-clock text-turn duration in latency.e2e_ms

The following fields remain null or explicitly labelled as not measured: STT processing, endpointing, LLM TTFT, TTS TTFB, barge-in and interruption recovery. The trace uses input_mode=text and latency_basis=text_input_to_completed_response. These numbers are not microphone-to-audio latency or speech pipeline latency.

### Optional structured task-state extension

Correction Cascade v0 adds an optional voice_trace.task_state object. The v2 trace model accepts additional top-level trace fields; older scenarios omit metadata entirely, so existing protocol-v2 requests remain unchanged.

Example shape (illustrative schema only; values must come from the current mock tool service, not a fabricated response):

    {
      "task_state": {
        "schema_version": "correction-cascade.v0",
        "initial": {},
        "final": {},
        "tool_events": []
      }
    }

- initial is a deep copy of the scenario's seeded state before the first turn.
- final is a deep copy of the mock state after the final turn.
- tool_events records actual tool invocations performed in this run, with their turn index.
- The expected final state remains in the scenario's assertions; it is not supplied to the LiveKit agent's instructions.

## New Pixi assertions

Three backwards-compatible assertion kinds are added:

- last_tool_argument_equals: compare a named argument on the last observed invocation of a specified tool.
- tool_call_count: require an exact count of observed invocations of a specified tool and require every matching invocation to report success.
- final_state_equals: compare a dot-separated path under voice_trace.task_state.final with an expected JSON value. Numeric list indexes are supported by the path reader.

Missing trace, tool, or final-state path evidence produces an inconclusive check (passed=null with an error); it never turns into a pass or an inferred failure. Existing assertion kinds retain their previous behaviour.

Scenario metadata is stored inside Pixi to identify the six fixed experiment scenarios during project seeding. It is not forwarded over the HTTP bridge. The bridge routes using the existing protocol-v2 scenario name field, so the v2 request shape remains unchanged.

## LiveKit implementation

The optional extra pins the inspected LiveKit Agents SDK release:

    cd backend
    pip install -e ".[dev,livekit]"

The wrapper uses LiveKit Agents' text-input testing interface:

1. Create an AgentSession using inference.LLM with stt=None, vad=None and tts=None.
2. Start a tool-enabled Agent.
3. Call session.run(user_input=..., input_modality="text") sequentially for each scenario turn.
4. Read assistant messages from the returned RunResult.events.
5. Record tool events from the isolated mock service.
6. Close the session and return one protocol-v2 result.

This is a provider/runtime wrapper example using the configured LiveKit Inference model. It is not evidence that a user's existing LiveKit agent code or provider credentials have already been configured or tested. To evaluate a different agent prompt/tool implementation, adapt livekit_runtime.py while keeping the session-per-scenario and evidence contracts.

## Local setup

Use three local processes. Never expose the development Pixi API or this bridge to a public network.

### 1. Install and configure

    cd backend
    python -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev,livekit]"

Configure the LiveKit credentials required by your selected LiveKit Inference model in your local shell (or a local ignored env file):

    export LIVEKIT_API_KEY="..."
    export LIVEKIT_API_SECRET="..."
    export PIXI_LIVEKIT_LLM_MODEL="your-supported-livekit-inference-model"
    export PIXI_LIVEKIT_AGENT_VERSION="your-immutable-agent-build-or-config-id"

Set PIXI_LIVEKIT_AGENT_VERSION to a meaningful immutable identifier. A practical value combines the agent source commit with a prompt/config revision. Use the exact same value in the bridge process and the runner process. Do not use a moving label such as latest.

### 2. Start the LiveKit bridge (loopback only)

From backend/:

    uvicorn app.correction_cascade.bridge_server:app --host 127.0.0.1 --port 8765

The endpoint checks that the client is connecting over loopback. Candidate runs are rejected in v0 because no isolated candidate staging mechanism is configured.

### 3. Start Pixi's development API

In another shell, from backend/ with the same virtual environment:

    export APP_ENV=development
    export PIXI_AGENT_ENDPOINT="http://127.0.0.1:8765/evaluate"
    export PIXI_AGENT_TIMEOUT_SECONDS=30
    uvicorn app.main:app --reload --port 8000

The APP_ENV=development setting is for local use only. Do not deploy this API/proxy publicly or change the production guard to make the experiment work.

### 4. Seed six scenarios

In another shell, from backend/:

    python -m app.correction_cascade.seed_project

This creates or finds a project named Correction Cascade v0 and creates any missing scenario definitions. If an existing scenario key has a different definition, the command stops rather than silently overwriting saved evidence. Choose a new project name when intentionally changing the v0 scenario set.

### 5. Run 30 baseline evaluations

Set the same immutable version identifier in this shell, then run:

    export PIXI_LIVEKIT_AGENT_VERSION="your-immutable-agent-build-or-config-id"
    python -m app.correction_cascade.run_suite --confirm-live

The runner requires --confirm-live, only accepts a loopback Pixi API URL, runs sequentially and checks that every response is live evidence with the expected agent version.

A batch ID is generated automatically. To resume the exact same requests after a local interruption, supply the same batch ID:

    python -m app.correction_cascade.run_suite --confirm-live --batch-id ccv0-your-batch-id

To start a new set of executions, use a new batch ID or omit the option.

Results are written to backend/app/correction_cascade/results/ as JSONL and a summary JSON file. These are ignored by Git. They are observed outputs only; do not write or publish results until the suite has actually run.

## Local CI tests

The standard backend test suite does not require LiveKit credentials or install the optional LiveKit extra. Tests cover:

- Six scenario definitions and their keys.
- Mock tool-state mutations and compensating actions.
- Strict final-state and argument/count assertions.
- Missing structured evidence becoming inconclusive.
- Protocol-v2 response construction using a fake session factory.
- Candidate request rejection until safe candidate staging exists.

These tests validate Pixi's evaluation and bridge code paths. They do not verify external LiveKit model credentials, provider availability, model quality, or results from a real LLM run.

## Metrics and analysis

The v0 run report can calculate, from actual completed runs:

- scenario pass/fail/inconclusive counts
- final-state accuracy
- exact tool-call count and last-argument assertion outcomes
- tool service errors and duplicates
- observed scripted-text turn and scenario durations

Do not report WER, STT latency, endpointing delay, TTS first-byte, microphone-to-audio latency, interruption handling, or barge-in recovery from this phase. They are outside the scripted-text measurement scope.

## Known limitations

- The LLM is non-deterministic; five repetitions are a small pilot, not a statistically strong model benchmark.
- The mock tool service is deterministic and local; it does not represent a real vendor's transactional semantics.
- The scenario expected values are encoded in Pixi assertions and are not hidden from a malicious bridge; this is a development evaluation harness, not a secure benchmark server.
- The bridge returns baseline evidence only. Candidate requests are intentionally rejected until isolated candidate configuration/version selection is implemented.
- No audio samples are transported; no STT/TTS/VAD/interruption metrics are measured.
- Pixi's API remains development-only until authentication, project authorization, redaction, retention and other production controls are implemented.
