# awcp-patch-generator/generator/patch_engine.py

import ast
import re
import time
import logging
from typing import Dict, Any, Tuple

from config import config
from analyzer.ast_parser import analyze_code
from generator.prompts import SYSTEM_PROMPT, FEW_SHOT_USER, FEW_SHOT_ASSISTANT
from generator.llm_provider import LLMProvider, get_llm_provider

MAX_LLM_RETRIES = 3
LLM_RETRY_DELAY_SECONDS = 5


def _clean_llm_output(text: str) -> str:
    """Extracts Python code from LLM output, handling markdown fences anywhere in the response."""
    match = re.search(r'```(?:python)?\s*\n(.*?)```', text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return text.strip()


def _validate_generated_code(code: str) -> None:
    """Checks that generated code parses as valid Python."""
    try:
        ast.parse(code)
        logging.debug("Generated code passed syntax validation.")
    except SyntaxError as e:
        raise RuntimeError(f"LLM generated invalid Python syntax: {e}") from e


def _build_prompt(
    source_code: str,
    analysis_results: Dict[str, Any],
    instrumentation_type: str,
) -> str:
    """Constructs the full LLM prompt from analysis results and instrumentation type."""
    has_otel = analysis_results.get('has_otel_import', False)
    has_opa = analysis_results.get('has_opa_guardrail', False)
    has_flags = analysis_results.get('has_feature_flags', False)
    functions_with_writes = analysis_results.get('functions_with_writes', [])
    primary_function = functions_with_writes[0] if functions_with_writes else None

    apply_otel = instrumentation_type in ("both", "otel_only", "observability")
    apply_opa = instrumentation_type in ("both", "opa_only")
    apply_flags = instrumentation_type == "both"

    instructions = []
    step = 1

    if apply_otel and not has_otel:
        span_name = f"'{primary_function}'" if primary_function else "'agent_operation'"
        instructions.append(
            f"{step}. **OpenTelemetry Tracing:** Add `from opentelemetry import trace`, define "
            f"`tracer = trace.get_tracer(__name__)`, and wrap the core logic of each write-capable "
            f"function inside `with tracer.start_as_current_span({span_name}) as span:`. "
            f"Set span attributes for key parameters. Set OK status on success and ERROR status "
            f"with the exception message on failure."
        )
        step += 1

    if apply_opa and not has_opa:
        instructions.append(
            f"{step}. **OPA Policy Guardrail:** Add `from opa_guardrail import verify_opa_policy`. "
            "Before any state-changing call, add "
            "`if not verify_opa_policy(action='<action_name>', **relevant_kwargs): "
            "raise PermissionError('AWCP Governance: action blocked by OPA policy.')`. "
            "Map arguments directly from the function signature."
        )
        step += 1

    if apply_flags and not has_flags:
        instructions.append(
            f"{step}. **Feature Flag Check:** Add `from awcp_governor import awcp_flags`. "
            "At the very start of each write-capable function, add "
            "`if awcp_flags.get_boolean_value('safer_profile_active', False): "
            "raise PermissionError('AWCP Governance: Agent is in Read-Only Safety Profile.')`. "
            "This must be the first check, before OPA and before the span."
        )

    if not instructions:
        return ""

    instructions_text = "\n".join(instructions)

    return f"""{SYSTEM_PROMPT}

--- EXAMPLE ---
Input code:
```python
{FEW_SHOT_USER}
```

Correctly instrumented output:
```python
{FEW_SHOT_ASSISTANT}
```

--- YOUR TASK ---
Apply the following instrumentation to the code below:
{instructions_text}

Input code:
```python
{source_code}
```

Return ONLY the complete instrumented Python code. No explanation, no markdown fences, no extra text."""


def _generate_patch_with_llm(
    source_code: str,
    analysis_results: Dict[str, Any],
    llm_provider: LLMProvider,
    instrumentation_type: str,
) -> Tuple[str, Dict[str, int]]:
    """Calls the LLM with retry logic. Returns (patched_code, token_usage)."""
    prompt = _build_prompt(source_code, analysis_results, instrumentation_type)

    if not prompt:
        logging.info("No instrumentation gaps for the requested type. Returning original code.")
        return source_code, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    llm_config = {
        "temperature": 0.1,
        "max_output_tokens": 4096,
        "safety_settings": [],
    }

    last_error: Exception = RuntimeError("LLM generation failed after all retries.")
    for attempt in range(1, MAX_LLM_RETRIES + 1):
        try:
            logging.info(f"LLM generation attempt {attempt}/{MAX_LLM_RETRIES}...")
            raw_output, token_usage = llm_provider.generate_content(prompt, llm_config)
            patched_code = _clean_llm_output(raw_output)
            _validate_generated_code(patched_code)
            return patched_code, token_usage
        except Exception as e:
            last_error = e
            logging.warning(f"Attempt {attempt} failed: {e}")
            if attempt < MAX_LLM_RETRIES:
                logging.info(f"Retrying in {LLM_RETRY_DELAY_SECONDS}s...")
                time.sleep(LLM_RETRY_DELAY_SECONDS)

    raise RuntimeError(
        f"Patch generation failed after {MAX_LLM_RETRIES} attempts: {last_error}"
    ) from last_error


def generate_telemetry_patch(
    source_code: str,
    analysis_results: Dict[str, Any],
    instrumentation_type: str = "both",
) -> Tuple[str, Dict[str, int]]:
    """
    Main entry point for the patch generation pipeline.
    Returns (patched_code, token_usage).
    """
    llm_provider = get_llm_provider(config)
    patched_code, token_usage = _generate_patch_with_llm(
        source_code, analysis_results, llm_provider, instrumentation_type
    )

    if patched_code != source_code:
        try:
            post_analysis = analyze_code(patched_code)
            if post_analysis.get("is_under_instrumented"):
                logging.warning(
                    "Post-patch validation: instrumentation gaps remain in the generated patch. "
                    "Manual review recommended."
                )
            else:
                logging.info("Post-patch validation passed: all gaps are closed.")
        except Exception as e:
            logging.warning(f"Post-patch validation could not run: {e}")

    return patched_code, token_usage
