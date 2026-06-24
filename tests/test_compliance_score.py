# tests/test_compliance_score.py

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyzer.compliance_score import calculate_score, aggregate_repository_score


# ── Fixtures ───────────────────────────────────────────────────────────────────

def _analysis(has_otel=False, has_opa=False, has_flags=False, write_methods=None):
    return {
        "has_otel_import":      has_otel,
        "has_opa_guardrail":    has_opa,
        "has_feature_flags":    has_flags,
        "detected_write_methods": write_methods if write_methods is not None else ["save"],
    }


def _read_only(has_otel=False):
    return {
        "has_otel_import":      has_otel,
        "has_opa_guardrail":    False,
        "has_feature_flags":    False,
        "detected_write_methods": [],
    }


# ── Single-file score ──────────────────────────────────────────────────────────

class TestCalculateScore:
    def test_fully_compliant_with_writes_scores_100(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True, has_flags=True))
        assert result["score"] == 100

    def test_no_hooks_scores_0(self):
        result = calculate_score(_analysis())
        assert result["score"] == 0

    def test_otel_only_partial_score(self):
        result = calculate_score(_analysis(has_otel=True))
        assert 0 < result["score"] < 100

    def test_opa_only_partial_score(self):
        result = calculate_score(_analysis(has_opa=True))
        assert 0 < result["score"] < 100

    def test_flags_only_partial_score(self):
        result = calculate_score(_analysis(has_flags=True))
        assert 0 < result["score"] < 100

    def test_otel_plus_opa_no_flags(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True))
        # Should be higher than either alone but below 100
        only_otel = calculate_score(_analysis(has_otel=True))["score"]
        only_opa  = calculate_score(_analysis(has_opa=True))["score"]
        combined  = result["score"]
        assert combined > only_otel
        assert combined > only_opa
        assert combined < 100

    # Read-only files (no write methods detected)
    def test_read_only_with_otel_scores_100(self):
        result = calculate_score(_read_only(has_otel=True))
        assert result["score"] == 100

    def test_read_only_without_otel_scores_0(self):
        result = calculate_score(_read_only(has_otel=False))
        assert result["score"] == 0

    def test_score_range(self):
        for otel in (True, False):
            for opa in (True, False):
                for flags in (True, False):
                    result = calculate_score(_analysis(has_otel=otel, has_opa=opa, has_flags=flags))
                    assert 0 <= result["score"] <= 100


# ── Return-value structure ─────────────────────────────────────────────────────

class TestScoreStructure:
    def test_has_required_keys(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True, has_flags=True))
        for key in ("score", "grade", "risk_label", "breakdown"):
            assert key in result, f"Missing key: {key}"

    def test_grade_is_letter(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True, has_flags=True))
        assert result["grade"] in ("A", "B", "C", "D", "F")

    def test_grade_a_for_100(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True, has_flags=True))
        assert result["grade"] == "A"
        assert result["risk_label"] == "Compliant"

    def test_grade_f_for_0(self):
        result = calculate_score(_analysis())
        assert result["grade"] == "F"
        assert result["risk_label"] == "Non-Compliant"

    def test_breakdown_keys(self):
        result = calculate_score(_analysis(has_otel=True))
        bd = result["breakdown"]
        for hook in ("otel", "opa", "feature_flags"):
            assert hook in bd
            assert "present" in bd[hook]
            assert "points" in bd[hook]
            assert "max" in bd[hook]

    def test_breakdown_present_flag_matches_input(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=False, has_flags=True))
        bd = result["breakdown"]
        assert bd["otel"]["present"] is True
        assert bd["opa"]["present"] is False
        assert bd["feature_flags"]["present"] is True

    def test_breakdown_points_match_score(self):
        result = calculate_score(_analysis(has_otel=True, has_opa=True, has_flags=True))
        bd = result["breakdown"]
        total = sum(bd[h]["points"] for h in ("otel", "opa", "feature_flags"))
        assert total == result["score"]


# ── Repository aggregate ───────────────────────────────────────────────────────

def _scores(*values):
    """Build list-of-dicts expected by aggregate_repository_score."""
    return [{"score": v} for v in values]


class TestAggregateRepositoryScore:
    def test_empty_list_returns_zero(self):
        result = aggregate_repository_score([])
        assert result["score"] == 0

    def test_single_score_returned_as_is(self):
        result = aggregate_repository_score(_scores(80))
        assert result["score"] == 80

    def test_average_of_multiple_scores(self):
        result = aggregate_repository_score(_scores(0, 100))
        assert result["score"] == 50

    def test_all_100_gives_100(self):
        result = aggregate_repository_score(_scores(100, 100, 100))
        assert result["score"] == 100
        assert result["grade"] == "A"

    def test_all_0_gives_0(self):
        result = aggregate_repository_score(_scores(0, 0, 0))
        assert result["score"] == 0
        assert result["grade"] == "F"

    def test_result_has_grade_and_risk_label(self):
        result = aggregate_repository_score(_scores(75))
        assert "grade" in result
        assert "risk_label" in result
