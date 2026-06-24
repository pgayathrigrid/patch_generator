# awcp-patch-generator/scanner/report_generator.py

import json
from datetime import datetime, timezone
from typing import Dict, Any, List

from analyzer.compliance_score import calculate_score, aggregate_repository_score


def generate_compliance_report(scan_report: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enriches a raw scan report with per-file governance scores, gap counts,
    repository-level aggregate score, and a plain-English risk summary.
    """
    details = scan_report.get("details", [])

    # Compute per-file scores and collect gap counts from stored analysis fields
    file_scores: List[Dict[str, Any]] = []
    missing_otel  = 0
    missing_opa   = 0
    missing_flags = 0

    for item in details:
        if item.get("status") == "error":
            continue

        # Build a minimal analysis dict from the fields the scanner now stores
        fake_analysis = {
            "detected_write_methods": item.get("writes_detected", []),
            "has_otel_import":        item.get("has_otel",         True),
            "has_opa_guardrail":      item.get("has_opa",          True),
            "has_feature_flags":      item.get("has_feature_flags", True),
        }

        # If the file was patched, treat it as fully compliant post-patch
        if item.get("status") == "patched":
            file_scores.append({"score": 100})
        elif item.get("status") == "compliant":
            fs = calculate_score(fake_analysis)
            file_scores.append(fs)
        else:
            fs = calculate_score(fake_analysis)
            file_scores.append(fs)

        # Count pre-patch gaps (compliant files have no gaps by definition)
        if item.get("status") not in ("compliant", "error"):
            if not item.get("has_otel",          True): missing_otel  += 1
            if not item.get("has_opa",           True): missing_opa   += 1
            if not item.get("has_feature_flags", True): missing_flags += 1

    repo_score = aggregate_repository_score(file_scores)

    s = scan_report
    total     = s.get("files_scanned",   0)
    compliant = s.get("files_compliant", 0)
    patched   = s.get("files_patched",   0)
    failed    = s.get("files_failed",    0)
    compliance_rate = round((compliant + patched) / total * 100) if total else 0

    return {
        "generated_at":  datetime.now(timezone.utc).isoformat(),
        "target_path":   s.get("target_path", ""),
        "summary": {
            "files_scanned":        total,
            "files_compliant":      compliant,
            "files_patched":        patched,
            "files_failed":         failed,
            "files_needing_patch":  max(0, total - compliant - patched - failed),
            "compliance_rate_pct":  compliance_rate,
        },
        "governance_score":    repo_score,
        "instrumentation_gaps": {
            "missing_otel_count":          missing_otel,
            "missing_opa_count":           missing_opa,
            "missing_feature_flags_count": missing_flags,
        },
        "risk_summary": _build_risk_summary(
            repo_score["score"], missing_otel, missing_opa, missing_flags, total
        ),
        "token_usage":  s.get("total_token_usage", {}),
        "file_details": details,
    }


def _build_risk_summary(
    score: int, missing_otel: int, missing_opa: int, missing_flags: int, total: int
) -> str:
    if total == 0:
        return "No files scanned."
    parts = []
    if score >= 90:
        parts.append("Repository is in good governance shape.")
    elif score >= 70:
        parts.append("Repository has partial governance coverage — review flagged files.")
    elif score >= 50:
        parts.append("Repository is at risk — multiple governance gaps detected.")
    else:
        parts.append(
            "Repository is non-compliant — significant governance gaps require immediate attention."
        )
    if missing_otel:
        parts.append(f"{missing_otel} file(s) lack OpenTelemetry tracing (no audit trail).")
    if missing_opa:
        parts.append(
            f"{missing_opa} file(s) lack OPA policy guardrails (write operations are unguarded)."
        )
    if missing_flags:
        parts.append(
            f"{missing_flags} file(s) lack feature-flag safety checks (no kill switch)."
        )
    return " ".join(parts)


def report_to_json(report: Dict[str, Any]) -> str:
    return json.dumps(report, indent=2, default=str)


def report_to_markdown(report: Dict[str, Any]) -> str:
    s  = report["summary"]
    gs = report["governance_score"]
    gp = report["instrumentation_gaps"]

    lines = [
        "# AWCP Governance Compliance Report",
        "",
        f"**Generated:** {report['generated_at']}",
        f"**Target:** `{report['target_path']}`",
        "",
        "---",
        "## Summary",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Files Scanned | {s['files_scanned']} |",
        f"| Compliant | {s['files_compliant']} |",
        f"| Patched | {s['files_patched']} |",
        f"| Needing Patch | {s['files_needing_patch']} |",
        f"| Failed | {s['files_failed']} |",
        f"| Compliance Rate | {s['compliance_rate_pct']}% |",
        "",
        "---",
        "## Governance Score",
        "",
        f"**{gs['score']}/100 — Grade {gs['grade']} ({gs['risk_label']})**",
        "",
        f"- Compliant files (≥ 90): {gs['score_distribution'].get('compliant', 0)}",
        f"- Partially compliant (50–89): {gs['score_distribution'].get('partial', 0)}",
        f"- Non-compliant (< 50): {gs['score_distribution'].get('non_compliant', 0)}",
        "",
        "---",
        "## Instrumentation Gaps",
        "",
        "| Hook | Files Missing |",
        "|------|--------------|",
        f"| OpenTelemetry Tracing | {gp['missing_otel_count']} |",
        f"| OPA Policy Guardrail | {gp['missing_opa_count']} |",
        f"| Feature Flag Check | {gp['missing_feature_flags_count']} |",
        "",
        "---",
        "## Risk Summary",
        "",
        report["risk_summary"],
        "",
        "---",
        "## File Details",
        "",
        "| File | Status | Write Ops | Score | Tokens |",
        "|------|--------|-----------|-------|--------|",
    ]

    for item in report.get("file_details", []):
        writes  = len(item.get("writes_detected", []))
        g_score = item.get("governance_score", "—")
        tokens  = item.get("tokens_used", {}).get("total_tokens", 0) if item.get("tokens_used") else 0
        lines.append(
            f"| `{item['file']}` | {item['status']} | {writes} | {g_score} | {tokens:,} |"
        )

    lines += ["", "---", "", "*Generated by AWCP Patch Generator*"]
    return "\n".join(lines)
