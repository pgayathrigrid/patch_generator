# tests/test_explanation.py

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generator.explanation import explain_patch, PatchExplanation, HookExplanation


# ── Fixtures ───────────────────────────────────────────────────────────────────

def _analysis(has_otel=False, has_opa=False, has_flags=False, write_methods=None,
              functions=None):
    return {
        "has_otel_import":        has_otel,
        "has_opa_guardrail":      has_opa,
        "has_feature_flags":      has_flags,
        "detected_write_methods": write_methods or ["save", "delete"],
        "functions_with_writes":  functions or ["process_data"],
    }


def _call(instr_type="both", **kwargs):
    return explain_patch("agent.py", _analysis(**kwargs), instr_type)


# ── Return type ────────────────────────────────────────────────────────────────

class TestReturnType:
    def test_returns_patch_explanation(self):
        result = _call()
        assert isinstance(result, PatchExplanation)

    def test_hooks_are_hook_explanation_objects(self):
        result = _call()
        for hook in result.hooks:
            assert isinstance(hook, HookExplanation)

    def test_filename_preserved(self):
        exp = explain_patch("myfile.py", _analysis(), "both")
        assert exp.filename == "myfile.py"


# ── Hook presence ──────────────────────────────────────────────────────────────

class TestHookPresence:
    def test_both_mode_includes_three_hooks(self):
        result = _call(instr_type="both")
        hook_names = [h.hook_name for h in result.hooks]
        assert len(hook_names) == 3

    def test_otel_only_mode_single_hook(self):
        result = _call(instr_type="otel_only")
        assert len(result.hooks) == 1
        assert "OpenTelemetry" in result.hooks[0].hook_name

    def test_opa_only_mode_single_hook(self):
        result = _call(instr_type="opa_only")
        assert len(result.hooks) == 1
        assert "OPA" in result.hooks[0].hook_name

    def test_present_hook_marked_as_present(self):
        result = _call(has_otel=True)
        otel_hook = next(h for h in result.hooks if "OpenTelemetry" in h.hook_name)
        assert otel_hook.was_present is True

    def test_missing_hook_marked_as_not_present(self):
        result = _call(has_otel=False)
        otel_hook = next(h for h in result.hooks if "OpenTelemetry" in h.hook_name)
        assert otel_hook.was_present is False

    def test_opa_present_flag(self):
        exp = explain_patch("x.py", _analysis(has_opa=True), "both")
        opa_hook = next(h for h in exp.hooks if "OPA" in h.hook_name)
        assert opa_hook.was_present is True

    def test_flags_present_flag(self):
        exp = explain_patch("x.py", _analysis(has_flags=True), "both")
        flags_hook = next(h for h in exp.hooks if "Flag" in h.hook_name or "flag" in h.hook_name.lower())
        assert flags_hook.was_present is True


# ── Content quality ────────────────────────────────────────────────────────────

class TestContentQuality:
    def test_flagged_because_is_nonempty_string(self):
        result = _call()
        assert isinstance(result.flagged_because, str)
        assert len(result.flagged_because) > 10

    def test_rationale_is_nonempty_for_missing_hooks(self):
        result = _call(has_otel=False, has_opa=False)
        for hook in result.hooks:
            if not hook.was_present:
                assert hook.rationale and len(hook.rationale) > 5

    def test_action_is_nonempty_for_missing_hooks(self):
        result = _call(has_otel=False)
        otel_hook = next(h for h in result.hooks if "OpenTelemetry" in h.hook_name)
        assert otel_hook.action and len(otel_hook.action) > 5

    def test_detection_trigger_populated(self):
        result = _call()
        for hook in result.hooks:
            assert isinstance(hook.detection_trigger, str)

    def test_write_ops_detected_in_explanation(self):
        result = _call(write_methods=["save", "delete"])
        assert result.write_ops_detected == ["save", "delete"]

    def test_functions_targeted_in_explanation(self):
        result = _call(functions=["process_order"])
        assert result.functions_targeted == ["process_order"]


# ── to_text() ──────────────────────────────────────────────────────────────────

class TestToText:
    def test_to_text_returns_string(self):
        assert isinstance(_call().to_text(), str)

    def test_to_text_contains_filename(self):
        exp = explain_patch("agent.py", _analysis(), "both")
        assert "agent.py" in exp.to_text()

    def test_to_text_nonempty(self):
        text = _call().to_text()
        assert len(text) > 50


# ── to_dict() ─────────────────────────────────────────────────────────────────

class TestToDict:
    def test_to_dict_returns_dict(self):
        assert isinstance(_call().to_dict(), dict)

    def test_to_dict_has_expected_keys(self):
        d = _call().to_dict()
        for key in ("filename", "flagged_because", "hooks"):
            assert key in d

    def test_to_dict_hooks_are_dicts(self):
        d = _call().to_dict()
        for hook in d["hooks"]:
            assert isinstance(hook, dict)
            assert "hook_name" in hook
            assert "was_present" in hook
