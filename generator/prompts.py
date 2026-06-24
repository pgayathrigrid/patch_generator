SYSTEM_PROMPT = """
You are the Core Patch Generation Engine for the Agent Workforce Control Plane (AWCP).
Your task is to take an under-instrumented Python agent and inject the required governance hooks:
1. OpenTelemetry (OTel): Wrap functions inside a valid trace span using 'with tracer.start_as_current_span(...)'.
2. OPA Policy Callbacks: Gate write-capable functions using 'verify_opa_policy(...)'. Dynamically map parameters from the function signature to prevent NameError.
3. Feature-Flag Hooks: Wire the agent to check 'awcp_flags.get_boolean_value(...)' at the start of write-capable functions.

CRITICAL: Return ONLY raw, valid executable Python code. Do not wrap the output inside markdown blocks (such as ```python).
"""

FEW_SHOT_USER = """def update_record(target_id, payload):
    database.write(target_id, payload)
"""

FEW_SHOT_ASSISTANT = """from opentelemetry import trace
from opa_guardrail import verify_opa_policy
from awcp_governor import awcp_flags

tracer = trace.get_tracer("awcp.agent.patch")

def update_record(target_id, payload):
    # Hook 1: Feature Flag Check
    if awcp_flags.get_boolean_value("safer_profile_active", False):
        raise PermissionError("AWCP Governance: Agent forced into Read-Only Safety Profile.")

    # Hook 2: OPA Policy Guardrail
    if not verify_opa_policy(action="update_record", target_id=target_id):
        raise PermissionError("AWCP Governance: Write action blocked by OPA gate.")

    # Hook 3: OpenTelemetry Tracing Span
    with tracer.start_as_current_span("update_record") as span:
        span.set_attribute("target_id", str(target_id))
        try:
            database.write(target_id, payload)
            span.set_status(trace.Status(trace.StatusCode.OK))
        except Exception as e:
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
            raise
"""
