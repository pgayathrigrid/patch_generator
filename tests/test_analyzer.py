# awcp-patch-generator/tests/test_analyzer.py

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyzer.ast_parser import analyze_code

# ── Fixtures ──────────────────────────────────────────────────────────────────

UNPROTECTED_AGENT = """
def execute_payout(account_id: str, amount: float):
    external_api.update(id=account_id, status="PAID", amount=amount)
    return True
"""

OTEL_ONLY_AGENT = """
from opentelemetry import trace
tracer = trace.get_tracer(__name__)

def execute_payout(account_id: str, amount: float):
    with tracer.start_as_current_span("execute_payout"):
        external_api.update(id=account_id, status="PAID", amount=amount)
"""

FULLY_INSTRUMENTED = """
from opentelemetry import trace
from opa_guardrail import verify_opa_policy
from awcp_governor import awcp_flags

tracer = trace.get_tracer(__name__)

def execute_payout(account_id: str, amount: float):
    if awcp_flags.get_boolean_value("safer_profile_active", False):
        raise PermissionError("Read-Only Safety Profile.")
    if not verify_opa_policy(action="execute_payout", account_id=account_id):
        raise PermissionError("Blocked by OPA policy.")
    with tracer.start_as_current_span("execute_payout"):
        external_api.update(id=account_id, status="PAID", amount=amount)
"""

READ_ONLY_NO_OTEL = """
def get_balance(account_id: str) -> float:
    return account_store.fetch(account_id)
"""

READ_ONLY_WITH_OTEL = """
from opentelemetry import trace

def get_balance(account_id: str) -> float:
    return account_store.fetch(account_id)
"""

ASYNC_AGENT = """
async def send_payment(account_id: str, amount: float):
    await billing_api.transfer(account_id, amount)
"""

FEATURE_FLAGS_ONLY = """
from awcp_governor import awcp_flags

def get_balance(account_id: str) -> float:
    return account_store.fetch(account_id)
"""

SYNTAX_ERROR_CODE = "def bad_func(:\n    pass"

# ── Core compliance tests ─────────────────────────────────────────────────────

def test_unprotected_agent_is_flagged():
    result = analyze_code(UNPROTECTED_AGENT)
    assert result["is_under_instrumented"] is True
    assert not result["has_otel_import"]
    assert not result["has_opa_guardrail"]
    assert any("update" in m for m in result["detected_write_methods"])
    assert "execute_payout" in result["functions_with_writes"]


def test_otel_only_still_missing_opa():
    result = analyze_code(OTEL_ONLY_AGENT)
    assert result["is_under_instrumented"] is True
    assert result["has_otel_import"]
    assert not result["has_opa_guardrail"]


def test_fully_instrumented_is_compliant():
    result = analyze_code(FULLY_INSTRUMENTED)
    assert result["is_under_instrumented"] is False
    assert result["has_otel_import"]
    assert result["has_opa_guardrail"]
    assert result["has_feature_flags"]


def test_opa_call_does_not_create_false_positive():
    """Regression: active verify_opa_policy calls must not appear in detected_write_methods."""
    result = analyze_code(FULLY_INSTRUMENTED)
    opa_in_writes = [m for m in result["detected_write_methods"] if "verify_opa_policy" in m]
    assert opa_in_writes == [], f"OPA calls wrongly in detected_write_methods: {opa_in_writes}"


def test_read_only_without_otel_is_flagged():
    result = analyze_code(READ_ONLY_NO_OTEL)
    assert result["is_under_instrumented"] is True
    assert result["detected_write_methods"] == []


def test_read_only_with_otel_is_compliant():
    result = analyze_code(READ_ONLY_WITH_OTEL)
    assert result["is_under_instrumented"] is False


# ── Async function tests ──────────────────────────────────────────────────────

def test_async_function_writes_detected():
    """async def functions must be analyzed for write operations."""
    result = analyze_code(ASYNC_AGENT)
    assert any("transfer" in m for m in result["detected_write_methods"])


def test_async_function_tracked_in_functions_with_writes():
    """async def function names must appear in functions_with_writes."""
    result = analyze_code(ASYNC_AGENT)
    assert "send_payment" in result["functions_with_writes"], (
        f"Expected 'send_payment' in functions_with_writes, got: {result['functions_with_writes']}"
    )


def test_async_function_flagged_as_under_instrumented():
    result = analyze_code(ASYNC_AGENT)
    assert result["is_under_instrumented"] is True


# ── Feature flag tests ────────────────────────────────────────────────────────

def test_feature_flags_detected_via_import():
    result = analyze_code(FEATURE_FLAGS_ONLY)
    assert result["has_feature_flags"] is True


def test_feature_flags_detected_via_call():
    code = """
from awcp_governor import awcp_flags

def pay(account_id):
    if awcp_flags.get_boolean_value("safer_profile_active", False):
        raise PermissionError("read-only")
    billing.charge(account_id, 100)
"""
    result = analyze_code(code)
    assert result["has_feature_flags"] is True


def test_missing_feature_flags_reported():
    result = analyze_code(OTEL_ONLY_AGENT)
    assert result["has_feature_flags"] is False


# ── Other tests ───────────────────────────────────────────────────────────────

def test_functions_with_writes_populated():
    result = analyze_code(UNPROTECTED_AGENT)
    assert "execute_payout" in result["functions_with_writes"]


def test_functions_with_writes_empty_for_read_only():
    result = analyze_code(READ_ONLY_NO_OTEL)
    assert result["functions_with_writes"] == []


def test_multiple_functions_tracked():
    code = """
def pay(account_id):
    billing.charge(account_id, 100)

def refund(account_id):
    billing.refund(account_id, 100)
"""
    result = analyze_code(code)
    assert "pay" in result["functions_with_writes"]
    assert "refund" in result["functions_with_writes"]


def test_syntax_error_raises_value_error():
    raised = False
    try:
        analyze_code(SYNTAX_ERROR_CODE)
    except ValueError:
        raised = True
    assert raised, "Expected ValueError for invalid Python syntax"


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    passed = 0
    for t in tests:
        try:
            t()
            print(f"  PASS  {t.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"  FAIL  {t.__name__}: {e}")
        except Exception as e:
            print(f"  ERROR {t.__name__}: {e}")
    print(f"\n{passed}/{len(tests)} tests passed.")
