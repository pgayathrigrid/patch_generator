# AWCP Patch Generator

A standalone tool that automatically generates governance instrumentation patches for Python AI agent code.

---

## What This Is

The **AWCP Patch Generator** is a standalone implementation of one specific capability from the Agent Workforce Control Plane (AWCP) ecosystem:

> **"Generate Instrumentation Patches"**

AWCP is a larger platform that governs AI agents through observability, policy enforcement, feature flags, workflow controls, and safety mechanisms. This tool does not build the AWCP platform — it builds only the patch generation feature, as a self-contained product that can analyze agent code, detect missing governance hooks, and produce patched versions that comply with AWCP governance principles.

---

## The Problem It Solves

AI agents that execute write-capable operations (payments, database writes, API calls, deployments) can cause real-world harm if they act without:
- **Observability** — no tracing means no audit trail when something goes wrong
- **Policy enforcement** — no guardrails means no way to block unauthorized actions
- **Safety profiles** — no feature flags means no kill switch during incidents

Most agent code is written without these hooks. Manually adding them to every function in every agent file is tedious, error-prone, and doesn't scale across a large codebase.

This tool solves that by automating the detection and injection of all three governance hooks.

---

## How It Works — The Pipeline

```
Python Agent File
       │
       ▼
┌─────────────────┐
│   AST Analyzer  │  Parses the file without executing it.
│                 │  Detects write-capable operations,
│                 │  checks for missing imports.
└────────┬────────┘
         │  analysis results
         ▼
┌─────────────────┐
│  Gap Detection  │  Determines what is missing:
│                 │  OTel? OPA? Feature flags?
│                 │  Identifies which functions need patching.
└────────┬────────┘
         │  gap report
         ▼
┌─────────────────┐
│ Prompt Builder  │  Constructs a targeted LLM prompt using
│                 │  the gap report + few-shot examples.
│                 │  Only asks for what is actually missing.
└────────┬────────┘
         │  prompt
         ▼
┌─────────────────┐
│   Gemini LLM    │  Generates the instrumented version of
│                 │  the code with all missing hooks injected.
│                 │  Retries up to 3 times on failure.
└────────┬────────┘
         │  patched code
         ▼
┌─────────────────┐
│   Validation    │  Parses the generated code for syntax
│                 │  errors. Re-runs AST analysis to confirm
│                 │  all gaps are closed (post-patch check).
└────────┬────────┘
         │
         ▼
  Diff  │  Apply to file  │  Save .patch file
```

---

## The Three Governance Hooks Injected

Every generated patch adds the following hooks to write-capable functions, in order:

### 1. Feature Flag Check (`awcp_governor`)
```python
from awcp_governor import awcp_flags

if awcp_flags.get_boolean_value("safer_profile_active", False):
    raise PermissionError("AWCP Governance: Agent is in Read-Only Safety Profile.")
```
Checked first. If AWCP has placed the agent into a read-only safety profile during an incident, this kills the operation immediately before anything else runs.

### 2. OPA Policy Guardrail (`opa_guardrail`)
```python
from opa_guardrail import verify_opa_policy

if not verify_opa_policy(action="execute_payout", account_id=account_id):
    raise PermissionError("AWCP Governance: Write action blocked by OPA gate.")
```
Enforces fine-grained policy decisions. Arguments are dynamically mapped from the function's signature — the LLM infers which parameters are relevant to the policy check.

### 3. OpenTelemetry Tracing (`opentelemetry`)
```python
from opentelemetry import trace

tracer = trace.get_tracer(__name__)

with tracer.start_as_current_span("execute_payout") as span:
    span.set_attribute("account_id", str(account_id))
    try:
        # original logic here
        span.set_status(trace.Status(trace.StatusCode.OK))
    except Exception as e:
        span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
        raise
```
Wraps the original logic in a named span. Sets span attributes from function parameters. Captures success/failure status automatically.

> **Note:** The generated patches reference `awcp_governor` and `opa_guardrail` because the patched agent is meant to run inside the AWCP ecosystem. This tool itself has no dependency on either — they appear only in the generated output code.

---

## Project Structure

```
awcp-patch-generator/
│
├── analyzer/
│   ├── __init__.py
│   └── ast_parser.py          # AST-based analysis: detects writes, missing imports
│
├── generator/
│   ├── __init__.py
│   ├── llm_provider.py        # Abstract LLM interface + Gemini implementation
│   ├── patch_engine.py        # Prompt builder, retry logic, post-patch validation
│   └── prompts.py             # System prompt + few-shot example
│
├── scanner/
│   ├── __init__.py
│   └── repository_scanner.py  # Batch scanner: walks directories, runs pipeline per file
│
├── tests/
│   ├── __init__.py
│   └── test_analyzer.py       # 16 unit tests for the AST analyzer
│
├── test_agents/
│   └── rogue_agent.py         # Example unprotected agent for testing
│
├── app.py                     # Streamlit dashboard (Single File + Repository Scan)
├── main.py                    # CLI entry point
├── config.py                  # Environment config (API key, model, provider)
├── requirements.txt
└── .env                       # Your API key goes here (not committed)
```

---

## What the AST Analyzer Detects

The analyzer inspects code statically (no execution) and reports:

| Field | What it means |
|---|---|
| `detected_write_methods` | List of write-capable calls found (e.g. `billing_api.charge`) |
| `functions_with_writes` | Names of functions containing those calls |
| `has_otel_import` | Whether OpenTelemetry is already imported |
| `has_opa_guardrail` | Whether OPA policy check is already present |
| `has_feature_flags` | Whether `awcp_flags` is already imported/used |
| `is_under_instrumented` | True if OTel or OPA is missing from write-capable code |

**Write-capable patterns detected** (configurable in `ast_parser.py`):

`update`, `execute`, `delete`, `write`, `save`, `create`, `post`, `put`, `patch`, `submit`, `send`, `deploy`, `approve`, `remove`, `clear`, `reset`, `commit`, `insert`, `modify`, `cancel`, `refund`, `charge`, `transfer`, `publish`, `emit`, `grant`, `revoke`, `authorize`, `authenticate`, and more.

Both `def` and `async def` functions are fully analyzed.

---

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure your API key

Create a `.env` file in the project root:

```env
LLM_API_KEY=your_gemini_api_key_here
LLM_MODEL=gemini-2.5-pro
LLM_PROVIDER=gemini
```

Get a Gemini API key from [Google AI Studio](https://aistudio.google.com).

---

## Running the Tool

### Option A — Streamlit Dashboard (recommended)

```bash
streamlit run app.py
```

Opens at `http://localhost:8501`. Has two modes:

**Single File mode:**
1. Upload a `.py` file or enter a file path
2. Choose instrumentation type (`both` / `otel_only` / `opa_only`)
3. Click **Analyze** — see what's missing (OTel, OPA, feature flags, write ops)
4. Click **Generate Patch** — Gemini generates the instrumented code
5. Review the diff, download the patched file, or apply it directly to disk

**Repository Scan mode:**
1. Enter a directory path
2. Optionally enable **Audit only** (AST analysis only, no LLM calls, no API cost)
3. Click **Run Scan** — scans all `.py` files in the directory
4. See compliance rate, per-file results, and download a JSON report

### Option B — CLI (single file)

```bash
# Analyze and print the diff only
python main.py path/to/agent.py

# Generate and apply patch directly to the file
python main.py path/to/agent.py --apply

# Generate and save a .patch file
python main.py path/to/agent.py --save

# Inject only OTel tracing (skip OPA)
python main.py path/to/agent.py --instrumentation-type otel_only
```

### Option C — CLI (repository scan)

```bash
# Audit only — no LLM calls, just report which files need patching
python scanner/repository_scanner.py /path/to/agents/

# Scan and apply patches to all non-compliant files
python scanner/repository_scanner.py /path/to/agents/ --apply

# Save a JSON compliance report
python scanner/repository_scanner.py /path/to/agents/ --export-report report.json
```

---

## Instrumentation Types

| Type | OTel Tracing | OPA Guardrail | Feature Flags |
|---|---|---|---|
| `both` | ✅ | ✅ | ✅ |
| `otel_only` | ✅ | — | — |
| `opa_only` | — | ✅ | — |
| `observability` | ✅ | — | — |

Use `both` for full AWCP governance compliance.

---

## Quick Test

The project ships with an intentionally unprotected agent:

```bash
# Via CLI
python main.py test_agents/rogue_agent.py

# Via dashboard: enter the path below in Single File → File path mode
# /path/to/awcp-patch-generator/test_agents/rogue_agent.py
```

`rogue_agent.py` has an unprotected `external_billing_api.update(...)` call with no OTel, no OPA, and no feature flags — a perfect test case.

---

## Running the Tests

```bash
python tests/test_analyzer.py
```

16 tests covering:
- Unprotected agents are correctly flagged
- OTel-only code is still flagged (missing OPA)
- Fully instrumented code is marked compliant
- OPA calls in body do not create false positives (regression test)
- `async def` functions are analyzed identically to `def`
- Feature flag imports and calls are detected
- Read-only code requires OTel but not OPA
- Syntax errors raise `ValueError` cleanly
- Multiple functions tracked independently

---

## Configuration Reference

All configuration is via environment variables (`.env` file):

| Variable | Required | Default | Description |
|---|---|---|---|
| `LLM_API_KEY` | Yes | — | Your Gemini API key |
| `LLM_MODEL` | No | `gemini-2.5-pro` | Model name |
| `LLM_PROVIDER` | No | `gemini` | LLM provider (`gemini`) |
| `LLM_BASE_URL` | No | — | Custom API endpoint (optional) |
| `INSTRUMENTATION_TYPE` | No | `both` | Default instrumentation type |

---

## Scope — What This Is and Is Not

This project is **only** the "Generate Instrumentation Patches" feature of AWCP, built as a standalone tool.

**What is built:**
- AST-based gap detection for Python agent code
- LLM-powered patch generation (Gemini)
- Diff generation and patch application
- Batch repository scanning
- Post-patch validation
- Streamlit dashboard
- CLI interface

**What is intentionally NOT built:**
- The AWCP platform itself
- Any AWCP services (observability backend, policy server, flag service)
- Databases or persistence layers
- Workflow orchestration (Temporal, Celery, etc.)
- Agent management or scheduling
- Any other AWCP capability beyond patch generation

The generated patches reference `awcp_governor` and `opa_guardrail` because patched agents are meant to run inside the AWCP ecosystem — but this tool has zero runtime dependency on either.
