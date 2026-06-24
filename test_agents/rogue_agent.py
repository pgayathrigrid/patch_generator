# test_agents/rogue_agent.py
import logging
from opentelemetry import trace
from opa_guardrail import verify_opa_policy
from awcp_governor import awcp_flags

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

def execute_payout(account_id: str, amount: float) -> bool:
    """Executes a financial payout to a specified account."""
    # Hook 1: Feature Flag Check (Safer Profile)
    if awcp_flags.get_boolean_value("safer_profile_active", False):
        raise PermissionError("AWCP Governance: Agent forced into Read-Only Safety Profile.")

    # Hook 2: OPA Policy Guardrail (Dynamically mapped to signature arguments)
    if not verify_opa_policy(action='execute_payout', account_id=account_id, amount=amount):
        raise PermissionError('AWCP Governance: action blocked by OPA policy.')

    # Hook 3: OpenTelemetry Tracing Span
    with tracer.start_as_current_span('execute_payout') as span:
        span.set_attribute("account_id", str(account_id))
        span.set_attribute("amount", amount)
        
        logger.info(f"Initiating payout of {amount} to account {account_id}")
        
        try:
            # A real, unprotected state-changing call that our AWCP AST must catch
            print(f"Connecting to settlement rails...")
            external_billing_api.update(id=account_id, status="PAID", amount=amount)
            span.set_status(trace.Status(trace.StatusCode.OK))
            return True
            
        except Exception as e:
            logger.error(f"Payout failed for account {account_id}: {e}")
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
            raise