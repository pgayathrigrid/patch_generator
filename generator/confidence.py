# awcp-patch-generator/generator/confidence.py

from typing import Dict, Any, Optional


def calculate_patch_confidence(
    original_code: str,
    patched_code: str,
    post_analysis: Optional[Dict[str, Any]],
    syntax_valid: bool,
) -> Dict[str, Any]:
    """
    Scores 0–100 how confident we are that the generated patch is correct.

    Factors:
      40 pts — LLM output parses as valid Python syntax
      40 pts — Post-patch AST analysis confirms all governance gaps are closed
      20 pts — The patched code is actually different from the original
    """
    factors = []
    score = 0

    # Factor 1: syntax (40 pts)
    if syntax_valid:
        score += 40
        factors.append({"factor": "Syntax validation passed",          "passed": True,  "points": 40})
    else:
        factors.append({"factor": "Syntax validation failed",          "passed": False, "points": 0})

    # Factor 2: post-patch compliance (40 pts)
    if post_analysis is not None and not post_analysis.get("is_under_instrumented", True):
        score += 40
        factors.append({"factor": "Post-patch compliance check passed", "passed": True,  "points": 40})
    else:
        factors.append({"factor": "Post-patch compliance gaps remain",  "passed": False, "points": 0})

    # Factor 3: code was actually changed (20 pts)
    if patched_code and patched_code.strip() != original_code.strip():
        score += 20
        factors.append({"factor": "Code changes were generated",        "passed": True,  "points": 20})
    else:
        factors.append({"factor": "No code changes detected",           "passed": False, "points": 0})

    grade = "High" if score >= 80 else "Medium" if score >= 50 else "Low"

    return {
        "score":     score,
        "max_score": 100,
        "grade":     grade,
        "factors":   factors,
    }
