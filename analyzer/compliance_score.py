# awcp-patch-generator/analyzer/compliance_score.py

from typing import Dict, Any, List


# Points awarded per hook for files WITH write operations (total = 100)
_WRITE_WEIGHTS = {"otel": 33, "opa": 34, "feature_flags": 33}


def _grade(score: int) -> str:
    if score >= 90: return "A"
    if score >= 70: return "B"
    if score >= 50: return "C"
    if score >= 30: return "D"
    return "F"


def _risk_label(score: int) -> str:
    if score >= 90: return "Compliant"
    if score >= 70: return "Partially Compliant"
    if score >= 50: return "At Risk"
    return "Non-Compliant"


def calculate_score(analysis: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculates a 0–100 governance compliance score for one file's analysis result.

    Scoring rules:
      - Files WITH write operations: OTel (33) + OPA (34) + Feature Flags (33) = 100
      - Read-only files: OTel present = 100, absent = 0  (OPA/flags not required)
    """
    has_writes = bool(analysis.get("detected_write_methods"))
    has_otel   = analysis.get("has_otel_import", False)
    has_opa    = analysis.get("has_opa_guardrail", False)
    has_flags  = analysis.get("has_feature_flags", False)

    if has_writes:
        score = (
            (_WRITE_WEIGHTS["otel"]          if has_otel  else 0)
            + (_WRITE_WEIGHTS["opa"]         if has_opa   else 0)
            + (_WRITE_WEIGHTS["feature_flags"] if has_flags else 0)
        )
        breakdown = {
            "otel":          {"present": has_otel,  "points": _WRITE_WEIGHTS["otel"]          if has_otel  else 0, "max": _WRITE_WEIGHTS["otel"],          "required": True},
            "opa":           {"present": has_opa,   "points": _WRITE_WEIGHTS["opa"]           if has_opa   else 0, "max": _WRITE_WEIGHTS["opa"],           "required": True},
            "feature_flags": {"present": has_flags, "points": _WRITE_WEIGHTS["feature_flags"] if has_flags else 0, "max": _WRITE_WEIGHTS["feature_flags"], "required": True},
        }
    else:
        score = 100 if has_otel else 0
        breakdown = {
            "otel":          {"present": has_otel,  "points": 100 if has_otel else 0, "max": 100, "required": True},
            "opa":           {"present": has_opa,   "points": 0,                       "max": 0,   "required": False},
            "feature_flags": {"present": has_flags, "points": 0,                       "max": 0,   "required": False},
        }

    return {
        "score":       score,
        "max_score":   100,
        "grade":       _grade(score),
        "risk_label":  _risk_label(score),
        "has_writes":  has_writes,
        "breakdown":   breakdown,
    }


def aggregate_repository_score(file_scores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregates per-file scores into a single repository-level governance score."""
    if not file_scores:
        return {
            "score": 0, "max_score": 100, "grade": "N/A",
            "risk_label": "No data", "file_count": 0,
            "score_distribution": {"compliant": 0, "partial": 0, "non_compliant": 0},
        }

    avg = round(sum(s["score"] for s in file_scores) / len(file_scores))
    return {
        "score":      avg,
        "max_score":  100,
        "grade":      _grade(avg),
        "risk_label": _risk_label(avg),
        "file_count": len(file_scores),
        "score_distribution": {
            "compliant":     sum(1 for s in file_scores if s["score"] >= 90),
            "partial":       sum(1 for s in file_scores if 50 <= s["score"] < 90),
            "non_compliant": sum(1 for s in file_scores if s["score"] < 50),
        },
    }
