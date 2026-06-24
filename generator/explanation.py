# awcp-patch-generator/generator/explanation.py

from dataclasses import dataclass, field
from typing import Dict, Any, List


_RATIONALE = {
    "otel": (
        "OpenTelemetry tracing creates an immutable audit trail for every write operation. "
        "Without it there is no visibility into what the agent did, when, or why — "
        "making post-incident investigation impossible."
    ),
    "opa": (
        "OPA policy guardrails gate write operations against AWCP's policy engine before "
        "they execute. Without this check the agent can perform state-changing actions "
        "that violate governance rules with no enforcement mechanism."
    ),
    "feature_flags": (
        "The AWCP safety-profile feature flag gives operators a real-time kill switch. "
        "If the agent needs to be placed into read-only mode during an incident, "
        "this check enforces it at the very start of every write-capable function."
    ),
}


@dataclass
class HookExplanation:
    hook_name: str
    was_present: bool
    detection_trigger: str
    action: str
    rationale: str


@dataclass
class PatchExplanation:
    filename: str
    flagged_because: str
    hooks: List[HookExplanation]
    functions_targeted: List[str]
    write_ops_detected: List[str]

    def to_text(self) -> str:
        lines = [
            f"Patch Explanation — {self.filename}",
            "=" * (22 + len(self.filename)),
            "",
            f"Flagged because: {self.flagged_because}",
            "",
        ]
        if self.write_ops_detected:
            lines.append("Write operations detected:")
            for op in self.write_ops_detected:
                lines.append(f"  · {op}")
            lines.append("")
        if self.functions_targeted:
            lines.append(f"Functions targeted: {', '.join(self.functions_targeted)}")
            lines.append("")
        for h in self.hooks:
            status = "Already present — no action taken" if h.was_present else "MISSING → Added"
            lines.append(f"[{h.hook_name}]  {status}")
            if not h.was_present:
                lines.append(f"  Detection : {h.detection_trigger}")
                lines.append(f"  Action    : {h.action}")
                lines.append(f"  Why       : {h.rationale}")
            lines.append("")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename":           self.filename,
            "flagged_because":    self.flagged_because,
            "functions_targeted": self.functions_targeted,
            "write_ops_detected": self.write_ops_detected,
            "hooks": [
                {
                    "hook_name":         h.hook_name,
                    "was_present":       h.was_present,
                    "detection_trigger": h.detection_trigger,
                    "action":            h.action,
                    "rationale":         h.rationale,
                }
                for h in self.hooks
            ],
        }


def explain_patch(
    filename: str,
    analysis: Dict[str, Any],
    instrumentation_type: str = "both",
) -> PatchExplanation:
    """
    Produces a structured explanation of why a file was flagged and what will be patched.
    Can be called before or after patch generation.
    """
    has_writes = bool(analysis.get("detected_write_methods"))
    write_ops  = analysis.get("detected_write_methods", [])
    functions  = analysis.get("functions_with_writes", [])
    has_otel   = analysis.get("has_otel_import", False)
    has_opa    = analysis.get("has_opa_guardrail", False)
    has_flags  = analysis.get("has_feature_flags", False)

    # Build the top-level "flagged because" sentence
    if has_writes:
        missing = []
        if not has_otel:  missing.append("OpenTelemetry tracing")
        if not has_opa:   missing.append("OPA policy guardrail")
        if not has_flags and instrumentation_type == "both":
            missing.append("feature flag safety check")
        preview = write_ops[:3]
        suffix = f" +{len(write_ops) - 3} more" if len(write_ops) > 3 else ""
        flagged_because = (
            f"Write-capable operations detected ({', '.join(preview)}{suffix}) "
            f"with missing governance hooks: {', '.join(missing) or 'none'}."
        )
    else:
        flagged_because = (
            "No write operations detected, but basic OpenTelemetry observability is absent."
        )

    apply_otel  = instrumentation_type in ("both", "otel_only", "observability")
    apply_opa   = instrumentation_type in ("both", "opa_only")
    apply_flags = instrumentation_type == "both"

    fn_str = ", ".join(functions) if functions else "module scope"
    hooks: List[HookExplanation] = []

    if apply_otel:
        trigger = (
            f"Write operation(s) detected in {fn_str}" if has_writes
            else "No observability instrumentation present"
        )
        action = (
            "No action needed — already present."
            if has_otel else
            "Added `from opentelemetry import trace`, defined `tracer = trace.get_tracer(__name__)`, "
            f"and wrapped core logic in `tracer.start_as_current_span(...)` with OK/ERROR status tracking."
        )
        hooks.append(HookExplanation(
            hook_name="OpenTelemetry Tracing",
            was_present=has_otel,
            detection_trigger=trigger,
            action=action,
            rationale=_RATIONALE["otel"],
        ))

    if apply_opa:
        trigger = (
            f"Write operation(s) in {fn_str} lack a policy gate" if has_writes
            else "No write operations — OPA gate not required."
        )
        action = (
            "No action needed — OPA guardrail already present."
            if has_opa else
            "Added `from opa_guardrail import verify_opa_policy` and inserted "
            "`if not verify_opa_policy(...): raise PermissionError(...)` before each write operation, "
            "with arguments mapped from the function signature."
        )
        hooks.append(HookExplanation(
            hook_name="OPA Policy Guardrail",
            was_present=has_opa,
            detection_trigger=trigger,
            action=action,
            rationale=_RATIONALE["opa"],
        ))

    if apply_flags:
        trigger = (
            f"Write operation(s) in {fn_str} lack a safety-profile check" if has_writes
            else "No write operations — feature flag check not required."
        )
        action = (
            "No action needed — feature flag check already present."
            if has_flags else
            "Added `from awcp_governor import awcp_flags` and inserted "
            "`if awcp_flags.get_boolean_value('safer_profile_active', False): raise PermissionError(...)` "
            "as the first check in each write-capable function."
        )
        hooks.append(HookExplanation(
            hook_name="Feature Flag Safety Check",
            was_present=has_flags,
            detection_trigger=trigger,
            action=action,
            rationale=_RATIONALE["feature_flags"],
        ))

    return PatchExplanation(
        filename=filename,
        flagged_because=flagged_because,
        hooks=hooks,
        functions_targeted=functions,
        write_ops_detected=write_ops,
    )
