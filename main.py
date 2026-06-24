# awcp-patch-generator/main.py

import sys
import os
import difflib
import ast
import logging
import argparse
from pathlib import Path

from config import config
from analyzer.ast_parser import analyze_code
from analyzer.compliance_score import calculate_score
from generator.patch_engine import generate_telemetry_patch
from generator.explanation import explain_patch
from generator.confidence import calculate_patch_confidence

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def _print_section(title: str):
    width = max(len(title) + 4, 50)
    print("\n" + "─" * width)
    print(f"  {title}")
    print("─" * width)


def save_patch_file(filepath: str, patch_content: str, original_code: str):
    patch_filename = f"{filepath}.patch"
    try:
        with open(patch_filename, "w", encoding="utf-8") as f:
            diff = difflib.unified_diff(
                original_code.splitlines(keepends=True),
                patch_content.splitlines(keepends=True),
                fromfile=f"a/{os.path.basename(filepath)}",
                tofile=f"b/{os.path.basename(filepath)}",
                lineterm="",
            )
            f.write("".join(diff))
        logging.info(f"Patch saved to: {patch_filename}")
    except IOError as e:
        logging.error(f"Failed to save patch file: {e}")


def run_patch_pipeline(
    file_path: str,
    apply_patch: bool,
    save_patch: bool,
    instrumentation_type: str,
):
    logging.info(f"Starting instrumentation pipeline for: {file_path}")

    if not os.path.exists(file_path):
        logging.error(f"File not found: {file_path}")
        sys.exit(1)

    try:
        with open(file_path, encoding="utf-8") as f:
            source_code = f.read()
    except IOError as e:
        logging.error(f"Error reading file: {e}")
        sys.exit(1)

    # ── Analysis ──
    _print_section("AST Analysis")
    try:
        analysis = analyze_code(source_code)
    except ValueError as e:
        logging.error(f"Syntax error: {e}")
        sys.exit(1)

    logging.info(
        f"Needs instrumentation: {analysis['is_under_instrumented']} | "
        f"Write ops: {analysis['detected_write_methods']} | "
        f"OTel: {analysis['has_otel_import']} | OPA: {analysis['has_opa_guardrail']} | "
        f"Flags: {analysis['has_feature_flags']}"
    )

    # ── Governance Score ──
    score_data = calculate_score(analysis)
    _print_section("Governance Score")
    print(f"  Score      : {score_data['score']}/100")
    print(f"  Grade      : {score_data['grade']}")
    print(f"  Status     : {score_data['risk_label']}")
    bd = score_data["breakdown"]
    print(f"  OTel       : {'✓' if bd['otel']['present'] else '✗'}  ({bd['otel']['points']}/{bd['otel']['max']} pts)")
    print(f"  OPA        : {'✓' if bd['opa']['present'] else '✗'}  ({bd['opa']['points']}/{bd['opa']['max']} pts)")
    print(f"  Feat. Flags: {'✓' if bd['feature_flags']['present'] else '✗'}  ({bd['feature_flags']['points']}/{bd['feature_flags']['max']} pts)")

    if not analysis["is_under_instrumented"]:
        logging.info("Code is already sufficiently instrumented. No patch needed.")
        return

    # ── Patch Explanation (pre-patch intent) ──
    explanation = explain_patch(
        filename=os.path.basename(file_path),
        analysis=analysis,
        instrumentation_type=instrumentation_type,
    )
    _print_section("Patch Explanation")
    print(explanation.to_text())

    # ── Generate Patch ──
    _print_section("Generating Patch")
    try:
        patched_code, token_usage = generate_telemetry_patch(
            source_code,
            analysis,
            instrumentation_type=instrumentation_type,
        )
        logging.info(f"Patch generated. Token usage: {token_usage}")
    except RuntimeError as e:
        logging.error(f"Patch generation failed: {e}")
        sys.exit(1)

    # ── Confidence Score ──
    try:
        post_analysis = analyze_code(patched_code)
        syntax_ok = True
    except ValueError:
        post_analysis = None
        syntax_ok = False

    confidence = calculate_patch_confidence(
        original_code=source_code,
        patched_code=patched_code,
        post_analysis=post_analysis,
        syntax_valid=syntax_ok,
    )
    _print_section("Patch Confidence")
    print(f"  Score  : {confidence['score']}/100  ({confidence['grade']})")
    for factor in confidence["factors"]:
        icon = "✓" if factor["passed"] else "✗"
        print(f"  {icon}  {factor['factor']}  (+{factor['points']} pts)")

    # ── Diff ──
    _print_section("Diff")
    diff = difflib.unified_diff(
        source_code.splitlines(keepends=True),
        patched_code.splitlines(keepends=True),
        fromfile=f"a/{os.path.basename(file_path)}",
        tofile=f"b/{os.path.basename(file_path)}",
        lineterm="",
    )
    diff_output = "".join(diff)
    if diff_output:
        print(diff_output)
    else:
        logging.warning("No differences — LLM returned identical code.")

    # ── Apply / Save ──
    if patched_code != source_code and diff_output:
        if apply_patch:
            try:
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(patched_code)
                logging.info(f"Patch applied to {file_path}.")
            except IOError as e:
                logging.error(f"Failed to write patch: {e}")
        if save_patch:
            save_patch_file(file_path, patched_code, source_code)
        if not apply_patch and not save_patch:
            logging.info("Use --apply or --save to persist changes.")
    elif patched_code == source_code:
        logging.info("LLM returned no code changes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Generate AWCP instrumentation patches for Python agent code."
    )
    parser.add_argument("file_path", help="Path to the Python file to analyze and patch.")
    parser.add_argument("--apply", action="store_true", help="Apply patch directly to the file.")
    parser.add_argument("--save",  action="store_true", help="Save patch as a .patch file.")
    parser.add_argument(
        "--instrumentation-type",
        default="both",
        choices=["both", "otel_only", "opa_only", "observability"],
        help="Instrumentation hooks to inject (default: both).",
    )
    args = parser.parse_args()

    if not config.LLM_API_KEY:
        logging.error("LLM_API_KEY not configured. Set it in your .env file.")
        sys.exit(1)

    try:
        run_patch_pipeline(
            file_path=args.file_path,
            apply_patch=args.apply,
            save_patch=args.save,
            instrumentation_type=args.instrumentation_type,
        )
    except Exception as e:
        logging.critical(f"Critical error: {e}")
        sys.exit(1)
