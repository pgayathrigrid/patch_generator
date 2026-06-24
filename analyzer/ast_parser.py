# awcp-patch-generator/analyzer/ast_parser.py

import ast
import json
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional


# Default patterns that indicate a write-capable / state-changing method call.
# These can be extended via write_patterns.json in the project root.
_DEFAULT_WRITE_PATTERNS = {
    # Data mutation
    "update", "execute", "delete", "write", "save", "create",
    "post", "put", "patch", "submit", "send", "deploy",
    "approve", "remove", "clear", "reset", "commit",
    "insert", "modify", "cancel", "refund", "charge", "transfer",
    "publish", "emit",
    # File / stream operations
    "flush", "truncate", "dump",
    # Bulk / ORM operations
    "merge", "upsert", "bulk_create", "bulk_update", "bulk_delete",
    # Notifications
    "notify", "broadcast", "push", "message", "alert",
    # Financial
    "withdraw", "deposit", "pay", "settle",
    # Process control
    "run", "start", "stop", "restart", "kill", "terminate",
    # Auth / permissions
    "grant", "revoke", "authorize", "authenticate",
    # Long-form compound names (kept for backward compatibility)
    "save_changes", "perform_transaction", "process_request",
    "handle_payment", "send_email", "upload_file", "download_file",
    "subscribe", "log",
}


def _load_custom_patterns() -> Dict[str, List[str]]:
    """Loads write_patterns.json from the project root if it exists."""
    patterns_file = Path(__file__).resolve().parent.parent / "write_patterns.json"
    if patterns_file.exists():
        try:
            with open(patterns_file, encoding="utf-8") as fh:
                data = json.load(fh)
            return {
                "additional_patterns": data.get("additional_patterns", []),
                "prefix_patterns":     data.get("prefix_patterns", []),
            }
        except Exception as exc:
            logging.warning(f"Could not load write_patterns.json: {exc}")
    return {"additional_patterns": [], "prefix_patterns": []}


class ASTParser(ast.NodeVisitor):
    def __init__(
        self,
        additional_patterns: List[str] = None,
        prefix_patterns: List[str] = None,
    ):
        self.detected_write_methods: List[str] = []
        self.functions_with_writes:  List[str] = []
        self.has_otel_import    = False
        self.has_opa_guardrail  = False
        self.has_feature_flags  = False
        self.otel_import_alias  = None
        self.opa_import_alias   = None
        self.current_function_name: Optional[str] = None
        self.current_function_args: List[str] = []

        self.dangerous_patterns: set = _DEFAULT_WRITE_PATTERNS | set(additional_patterns or [])
        self.prefix_patterns:    List[str] = list(prefix_patterns or [])

    # ── Visitor methods ────────────────────────────────────────────────────────

    def visit_FunctionDef(self, node):
        """Handles both `def` and `async def` — tracks which functions contain write ops."""
        original = self.current_function_name
        self.current_function_name = node.name
        self.current_function_args = [arg.arg for arg in node.args.args]

        writes_before = len(self.detected_write_methods)
        self.generic_visit(node)
        if len(self.detected_write_methods) > writes_before:
            self.functions_with_writes.append(node.name)

        self.current_function_name = original
        self.current_function_args = []

    # async def uses the same tracking logic as def
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            if alias.name == "opentelemetry":
                self.has_otel_import   = True
                self.otel_import_alias = alias.asname or alias.name
            if alias.name == "verify_opa_policy":
                self.has_opa_guardrail = True
                self.opa_import_alias  = alias.asname or alias.name
            if alias.name in ("awcp_governor", "awcp_flags"):
                self.has_feature_flags = True
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        module = node.module or ""
        if module == "opentelemetry":
            self.has_otel_import = True
            for name in node.names:
                if name.name == "trace":
                    self.otel_import_alias = name.asname or name.name
        elif module == "opa_guardrail":
            self.has_opa_guardrail = True
            for name in node.names:
                if name.name == "verify_opa_policy":
                    self.opa_import_alias = name.asname or name.name
        elif module == "awcp_governor":
            self.has_feature_flags = True
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        if isinstance(node.func, ast.Attribute):
            base_str    = self._get_attr_string(node.func.value)
            method_name = node.func.attr

            # Detect awcp_flags usage in the code body
            if base_str == "awcp_flags":
                self.has_feature_flags = True

            if self._is_write_method(method_name):
                call_str = f"{base_str}.{method_name}" if base_str else method_name
                self.detected_write_methods.append(call_str)
                logging.debug(
                    "Detected write method: %s in function %s",
                    call_str, self.current_function_name,
                )

        elif isinstance(node.func, ast.Name):
            fn = node.func.id
            if fn == self.opa_import_alias or fn == "verify_opa_policy":
                self.has_opa_guardrail = True  # active use confirms guardrail is present

        self.generic_visit(node)

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _is_write_method(self, method_name: str) -> bool:
        if method_name in self.dangerous_patterns:
            return True
        return any(method_name.startswith(p) for p in self.prefix_patterns)

    def _get_attr_string(self, node) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = self._get_attr_string(node.value)
            return f"{base}.{node.attr}"
        return ""


def analyze_code(source_code: str) -> Dict[str, Any]:
    """
    Analyzes Python source code for AWCP instrumentation gaps.

    Custom write-operation patterns are loaded from write_patterns.json
    in the project root if the file exists.
    """
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        raise ValueError(f"Invalid Python syntax in source code: {exc}") from exc

    custom = _load_custom_patterns()
    parser = ASTParser(
        additional_patterns=custom["additional_patterns"],
        prefix_patterns=custom["prefix_patterns"],
    )
    parser.visit(tree)

    has_writes   = bool(parser.detected_write_methods)
    missing_otel = not parser.has_otel_import
    missing_opa  = not parser.has_opa_guardrail

    # Core compliance: write ops require both OTel and OPA.
    # Read-only code still needs basic OTel observability.
    is_under_instrumented = (missing_otel or missing_opa) if has_writes else missing_otel

    return {
        "is_under_instrumented":  is_under_instrumented,
        "detected_write_methods": list(set(parser.detected_write_methods)),
        "functions_with_writes":  list(set(parser.functions_with_writes)),
        "has_otel_import":        parser.has_otel_import,
        "has_opa_guardrail":      parser.has_opa_guardrail,
        "has_feature_flags":      parser.has_feature_flags,
        "otel_alias":             parser.otel_import_alias,
        "opa_alias":              parser.opa_import_alias,
    }
