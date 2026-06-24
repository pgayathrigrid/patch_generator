# awcp-patch-generator/scanner/repository_scanner.py

import os
import sys
import ast
import argparse
import difflib
import logging
import json
from pathlib import Path
from typing import List, Dict, Any

# --- Resolve workspace root dynamically for imports ---
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from config import config
from analyzer.ast_parser import analyze_code
from generator.patch_engine import generate_telemetry_patch

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

DEFAULT_EXCLUDE_DIRS = {
    "venv", ".venv", "env", ".env", "node_modules", ".git", 
    "__pycache__", ".pytest_cache", ".eggs", "build", "dist"
}

DEFAULT_EXCLUDE_FILES = {
    "setup.py", "conftest.py", "config.py", "main.py"
}

class RepositoryScanner:
    def __init__(
        self, 
        repo_path: str, 
        exclude_dirs: set = DEFAULT_EXCLUDE_DIRS, 
        exclude_files: set = DEFAULT_EXCLUDE_FILES
    ):
        self.repo_path = Path(repo_path).resolve()
        self.exclude_dirs = exclude_dirs
        self.exclude_files = exclude_files
        
        self.scanned_files_count = 0
        self.patched_files_count = 0
        self.failed_files_count = 0
        self.up_to_date_files_count = 0
        self.total_tokens_consumed = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0
        }
        self.scan_results: List[Dict[str, Any]] = []

    def should_scan(self, file_path: Path) -> bool:
        """Determines if a given file matches scanner targets."""
        if file_path.suffix != ".py":
            return False
        if file_path.name in self.exclude_files:
            return False
        for part in file_path.parts:
            if part in self.exclude_dirs:
                return False
        return True

    def find_python_files(self) -> List[Path]:
        """Traverses directories to locate valid Python agent targets."""
        python_files = []
        if self.repo_path.is_file():
            if self.should_scan(self.repo_path):
                return [self.repo_path]
            return []

        for root, dirs, files in os.walk(self.repo_path):
            dirs[:] = [d for d in dirs if d not in self.exclude_dirs]
            for file in files:
                full_path = Path(root) / file
                if self.should_scan(full_path):
                    python_files.append(full_path)
        return python_files

    def run_scan(self, apply: bool = False, save_patches: bool = False, instrumentation_type: str = "both", audit_only: bool = False) -> Dict[str, Any]:
        """Runs the audit and patch execution pipeline across all repository files.

        When audit_only=True, only AST analysis is performed — no LLM calls are made.
        """
        logging.info(f"Starting repository-wide scan for: {self.repo_path}")
        if audit_only:
            logging.info("Audit-only mode: skipping patch generation.")
        target_files = self.find_python_files()
        total_files = len(target_files)

        for file_path in target_files:
            self.scanned_files_count += 1
            rel_path = file_path.relative_to(self.repo_path) if self.repo_path.is_dir() else file_path.name
            logging.info(f"[{self.scanned_files_count}/{total_files}] Auditing: {rel_path}")
            
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    source_code = f.read()
            except IOError as err:
                logging.error(f"Failed to read file {rel_path}: {err}")
                self.failed_files_count += 1
                continue

            try:
                analysis = analyze_code(source_code)
            except Exception as err:
                logging.error(f"AST analysis failure on {rel_path}: {err}")
                self.failed_files_count += 1
                self.scan_results.append({
                    "file": str(rel_path),
                    "status": "error",
                    "error": f"AST analysis failure: {str(err)}"
                })
                continue

            needs_patch = analysis.get("is_under_instrumented", False)

            if not needs_patch:
                self.up_to_date_files_count += 1
                self.scan_results.append({
                    "file":             str(rel_path),
                    "status":           "compliant",
                    "writes_detected":  analysis.get("detected_write_methods", []),
                    "has_otel":         analysis.get("has_otel_import"),
                    "has_opa":          analysis.get("has_opa_guardrail"),
                    "has_feature_flags": analysis.get("has_feature_flags"),
                    "governance_score": None,  # computed by report_generator
                })
                logging.info(f"↳ {rel_path} is compliant. Skipping.")
                continue

            logging.warning(f"↳ Compliance gaps detected in {rel_path}.")

            if audit_only:
                self.scan_results.append({
                    "file": str(rel_path),
                    "status": "needs_patch",
                    "writes_detected": analysis.get("detected_write_methods", []),
                    "has_otel": analysis.get("has_otel_import"),
                    "has_opa": analysis.get("has_opa_guardrail"),
                    "has_feature_flags": analysis.get("has_feature_flags"),
                })
                continue

            logging.info(f"↳ Commencing automated patching...")
            try:
                patched_code, token_usage = generate_telemetry_patch(
                    source_code, 
                    analysis, 
                    instrumentation_type=instrumentation_type
                )
                
                self.total_tokens_consumed["prompt_tokens"] += token_usage.get("prompt_tokens", 0)
                self.total_tokens_consumed["completion_tokens"] += token_usage.get("completion_tokens", 0)
                self.total_tokens_consumed["total_tokens"] += token_usage.get("total_tokens", 0)
                
                changes_made = patched_code != source_code
                if changes_made:
                    if apply:
                        with open(file_path, "w", encoding="utf-8") as f:
                            f.write(patched_code)
                        logging.info(f"↳ Successfully wrote patch changes to {rel_path}.")
                    
                    if save_patches:
                        patch_file_path = file_path.with_suffix(".py.patch")
                        diff = difflib.unified_diff(
                            source_code.splitlines(keepends=True),
                            patched_code.splitlines(keepends=True),
                            fromfile=f"a/{file_path.name}",
                            tofile=f"b/{file_path.name}",
                            lineterm=''
                        )
                        with open(patch_file_path, "w", encoding="utf-8") as pf:
                            pf.write("".join(diff))
                        logging.info(f"↳ Exported patch metadata file to: {patch_file_path.name}")
                
                self.patched_files_count += 1
                self.scan_results.append({
                    "file":             str(rel_path),
                    "status":           "patched" if changes_made else "no_change",
                    "tokens_used":      token_usage,
                    "writes_detected":  analysis.get("detected_write_methods", []),
                    "has_otel":         analysis.get("has_otel_import"),
                    "has_opa":          analysis.get("has_opa_guardrail"),
                    "has_feature_flags": analysis.get("has_feature_flags"),
                    "governance_score": None,
                })

            except Exception as err:
                logging.error(f"Failed to patch {rel_path}: {err}")
                self.failed_files_count += 1
                self.scan_results.append({
                    "file": str(rel_path),
                    "status": "error",
                    "error": f"Patch failure: {str(err)}"
                })

        summary_report = {
            "target_path": str(self.repo_path),
            "files_scanned": self.scanned_files_count,
            "files_compliant": self.up_to_date_files_count,
            "files_patched": self.patched_files_count,
            "files_failed": self.failed_files_count,
            "total_token_usage": self.total_tokens_consumed,
            "details": self.scan_results
        }
        
        self.print_summary(summary_report)
        return summary_report

    def print_summary(self, report: Dict[str, Any]):
        """Prints a structured execution diagnostic board."""
        print("\n" + "="*50)
        print("         AWCP SCANNER EXECUTION SUMMARY")
        print("="*50)
        print(f"Target Directory : {report['target_path']}")
        print(f"Files Audited    : {report['files_scanned']}")
        print(f"Compliant Files  : {report['files_compliant']}")
        print(f"Patched Files    : {report['files_patched']}")
        print(f"Failed Runs      : {report['files_failed']}")
        print("-"*50)
        print("Token Consumptions:")
        print(f"  Prompt Tokens     : {report['total_token_usage']['prompt_tokens']}")
        print(f"  Completion Tokens : {report['total_token_usage']['completion_tokens']}")
        print(f"  Total API Tokens  : {report['total_token_usage']['total_tokens']}")
        print("="*50 + "\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Recursively scan repository directories for out-of-compliance AI agents and generate patches."
    )
    parser.add_argument(
        "target_path",
        help="Path to the directory or file to scan."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write instrumented patch edits directly into original files."
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save patch diffs to individual '.py.patch' files."
    )
    parser.add_argument(
        "--instrumentation-type",
        default="both",
        choices=["both", "otel_only", "opa_only", "observability"],
        help="Defines instrumentation rules (Default: 'both')."
    )
    parser.add_argument(
        "--export-report",
        help="Path to save execution statistics output as a JSON report."
    )
    
    args = parser.parse_args()

    if not config.LLM_API_KEY:
        logging.error("LLM_API_KEY environment configuration is missing.")
        sys.exit(1)

    scanner = RepositoryScanner(args.target_path)
    report = scanner.run_scan(
        apply=args.apply, 
        save_patches=args.save, 
        instrumentation_type=args.instrumentation_type
    )

    if args.export_report:
        try:
            with open(args.export_report, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=4)
            logging.info(f"Saved execution report to: {args.export_report}")
        except Exception as e:
            logging.error(f"Failed to export report: {e}")