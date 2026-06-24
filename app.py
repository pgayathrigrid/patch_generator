# awcp-patch-generator/app.py

import difflib
import os
import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

st.set_page_config(
    page_title="AWCP Patch Generator",
    page_icon="⚙",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Config ────────────────────────────────────────────────────────────────────

@st.cache_resource
def _load_config():
    from config import config
    return config


def _api_status():
    cfg = _load_config()
    return bool(cfg.LLM_API_KEY), cfg.LLM_MODEL, cfg.LLM_PROVIDER


# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("## ⚙ AWCP")
    st.caption("Generate Instrumentation Patches")
    st.divider()

    api_ok, model_name, provider = _api_status()
    if api_ok:
        st.success("API key configured", icon="✅")
    else:
        st.error("LLM_API_KEY missing — set in .env", icon="🔴")
    st.write(f"**Model:** `{model_name}`")
    st.write(f"**Provider:** `{provider}`")
    st.divider()

    page = st.radio("Navigation", ["Single File", "Repository Scan"],
                    label_visibility="collapsed")
    st.divider()
    st.caption("AWCP · Standalone Patch Generator")


# ── Shared helpers ────────────────────────────────────────────────────────────

def _score_color(score: int) -> str:
    if score >= 90: return "green"
    if score >= 70: return "blue"
    if score >= 50: return "orange"
    return "red"


def render_governance_score(score_data: dict, label: str = "Governance Score"):
    score = score_data["score"]
    col1, col2 = st.columns([1, 3])
    with col1:
        st.metric(label, f"{score}/100", delta=f"Grade {score_data['grade']}")
    with col2:
        st.progress(score / 100)
        color = _score_color(score)
        st.markdown(
            f"<span style='color:{color}; font-weight:bold'>{score_data['risk_label']}</span>",
            unsafe_allow_html=True,
        )
        bd = score_data.get("breakdown", {})
        if bd:
            cols = st.columns(3)
            for col, (key, label_str) in zip(cols, [
                ("otel", "OTel"), ("opa", "OPA"), ("feature_flags", "Feat. Flags")
            ]):
                pts = bd.get(key, {})
                icon = "✅" if pts.get("present") else "❌"
                col.caption(f"{icon} {label_str}: {pts.get('points', 0)}/{pts.get('max', 0)} pts")


def render_analysis(analysis: dict):
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Write Ops Detected", len(analysis["detected_write_methods"]))
    c2.metric("OpenTelemetry", "✅ Present" if analysis["has_otel_import"] else "❌ Missing")
    c3.metric("OPA Guardrail",  "✅ Present" if analysis["has_opa_guardrail"] else "❌ Missing")
    c4.metric("Feature Flags",  "✅ Present" if analysis.get("has_feature_flags") else "❌ Missing")

    if analysis["detected_write_methods"]:
        with st.expander("Detected write operations"):
            for m in analysis["detected_write_methods"]:
                st.code(m, language=None)

    if analysis["functions_with_writes"]:
        st.write("**Functions requiring instrumentation:** "
                 + ", ".join(f"`{f}`" for f in analysis["functions_with_writes"]))


def render_explanation(explanation):
    with st.expander("Why was this file flagged?", expanded=True):
        st.info(explanation.flagged_because)
        for hook in explanation.hooks:
            if hook.was_present:
                st.markdown(f"**{hook.hook_name}** — ✅ Already present, no action needed.")
            else:
                st.markdown(f"**{hook.hook_name}** — ❌ Missing → Added")
                c1, c2 = st.columns([1, 2])
                with c1:
                    st.caption("Action")
                    st.write(hook.action)
                with c2:
                    st.caption("Why it matters")
                    st.write(hook.rationale)
            st.divider()


def render_confidence(confidence: dict):
    score = confidence["score"]
    col1, col2 = st.columns([1, 3])
    with col1:
        st.metric("Patch Confidence", f"{score}/100", delta=confidence["grade"])
    with col2:
        st.progress(score / 100)
        for factor in confidence["factors"]:
            icon = "✅" if factor["passed"] else "❌"
            st.caption(f"{icon} {factor['factor']}  (+{factor['points']} pts)")


def build_diff(original: str, patched: str, filename: str) -> str:
    return "".join(difflib.unified_diff(
        original.splitlines(keepends=True),
        patched.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
        lineterm="",
    ))


# ── Single File ───────────────────────────────────────────────────────────────

if page == "Single File":
    st.title("Generate Instrumentation Patch")
    st.caption("Analyze a Python agent file for governance gaps and generate an instrumentation patch.")

    col_left, col_right = st.columns([3, 1])
    with col_left:
        input_method = st.radio("Input", ["Upload file", "File path"],
                                horizontal=True, label_visibility="collapsed")
    with col_right:
        instr_type = st.selectbox(
            "Instrumentation type",
            ["both", "otel_only", "opa_only", "observability"],
            help="**both** — all 3 hooks | **otel_only** — tracing | **opa_only** — policy | **observability** — OTel alias",
        )

    source_code = None
    file_name = "agent.py"
    file_path_on_disk = None

    if input_method == "Upload file":
        uploaded = st.file_uploader("Python file", type=["py"], label_visibility="collapsed")
        if uploaded:
            source_code = uploaded.read().decode("utf-8")
            file_name = uploaded.name
    else:
        path_input = st.text_input("File path", placeholder="/path/to/agent.py",
                                   label_visibility="collapsed")
        if path_input:
            if os.path.isfile(path_input):
                with open(path_input, encoding="utf-8") as fh:
                    source_code = fh.read()
                file_name = os.path.basename(path_input)
                file_path_on_disk = path_input
            else:
                st.error(f"File not found: `{path_input}`")

    if source_code:
        with st.expander("Source code"):
            st.code(source_code, language="python")

        if st.button("Analyze", type="primary", use_container_width=True):
            from analyzer.ast_parser import analyze_code
            from analyzer.compliance_score import calculate_score

            with st.spinner("Running AST analysis..."):
                try:
                    analysis = analyze_code(source_code)
                    score_data = calculate_score(analysis)
                    st.session_state.update({
                        "sf_analysis":   analysis,
                        "sf_score":      score_data,
                        "sf_source":     source_code,
                        "sf_name":       file_name,
                        "sf_path":       file_path_on_disk,
                        "sf_instr_type": instr_type,
                    })
                    for k in ("sf_patched", "sf_diff", "sf_tokens", "sf_validated",
                              "sf_confidence", "sf_explanation"):
                        st.session_state.pop(k, None)
                except ValueError as exc:
                    st.error(f"Syntax error in file: {exc}")
                except Exception as exc:
                    st.error(f"Analysis failed: {exc}")

    # ── Analysis results ──────────────────────────────────────────────────────
    if "sf_analysis" in st.session_state:
        st.divider()
        st.subheader("Analysis Results")
        analysis = st.session_state["sf_analysis"]
        render_analysis(analysis)

        st.subheader("Governance Score")
        render_governance_score(st.session_state["sf_score"])

        if not analysis["is_under_instrumented"]:
            st.success("This file is fully instrumented — no patch needed.")
        else:
            st.warning("Instrumentation gaps detected.")

            if not api_ok:
                st.error("Cannot generate patch — configure `LLM_API_KEY` in your `.env` file.")
            elif st.button("Generate Patch", type="primary", use_container_width=True):
                from analyzer.ast_parser import analyze_code
                from analyzer.compliance_score import calculate_score
                from generator.patch_engine import generate_telemetry_patch
                from generator.explanation import explain_patch
                from generator.confidence import calculate_patch_confidence

                with st.spinner("Calling LLM — this may take 10–30 seconds..."):
                    try:
                        explanation = explain_patch(
                            filename=st.session_state["sf_name"],
                            analysis=analysis,
                            instrumentation_type=st.session_state["sf_instr_type"],
                        )
                        patched, tokens = generate_telemetry_patch(
                            st.session_state["sf_source"],
                            analysis,
                            instrumentation_type=st.session_state["sf_instr_type"],
                        )
                        diff = build_diff(
                            st.session_state["sf_source"],
                            patched,
                            st.session_state["sf_name"],
                        )
                        try:
                            post = analyze_code(patched)
                            syntax_ok = True
                        except Exception:
                            post = None
                            syntax_ok = False

                        confidence = calculate_patch_confidence(
                            original_code=st.session_state["sf_source"],
                            patched_code=patched,
                            post_analysis=post,
                            syntax_valid=syntax_ok,
                        )
                        post_score = calculate_score(post) if post else None

                        st.session_state.update({
                            "sf_patched":     patched,
                            "sf_diff":        diff,
                            "sf_tokens":      tokens,
                            "sf_validated":   (post is not None and not post.get("is_under_instrumented")),
                            "sf_confidence":  confidence,
                            "sf_explanation": explanation,
                            "sf_post_score":  post_score,
                        })
                    except Exception as exc:
                        st.error(f"Patch generation failed: {exc}")

    # ── Patch output ──────────────────────────────────────────────────────────
    if "sf_patched" in st.session_state:
        st.divider()
        st.subheader("Patch Explanation")
        render_explanation(st.session_state["sf_explanation"])

        st.subheader("Generated Patch")

        validated = st.session_state.get("sf_validated")
        if validated is True:
            st.success("Post-patch validation passed — all instrumentation gaps are closed.")
        elif validated is False:
            st.warning("Post-patch validation: some gaps may remain. Manual review recommended.")

        # Confidence score
        st.subheader("Patch Confidence")
        render_confidence(st.session_state["sf_confidence"])

        # Post-patch governance score
        post_score = st.session_state.get("sf_post_score")
        if post_score:
            st.subheader("Post-Patch Governance Score")
            render_governance_score(post_score, label="Score After Patching")

        # Token usage
        tokens = st.session_state.get("sf_tokens", {})
        t1, t2, t3 = st.columns(3)
        t1.metric("Prompt Tokens",     tokens.get("prompt_tokens", 0))
        t2.metric("Completion Tokens", tokens.get("completion_tokens", 0))
        t3.metric("Total Tokens",      tokens.get("total_tokens", 0))

        tab_diff, tab_full = st.tabs(["Diff", "Full Patched Code"])
        with tab_diff:
            diff = st.session_state["sf_diff"]
            if diff:
                st.code(diff, language="diff")
            else:
                st.info("LLM returned no changes to the source code.")
        with tab_full:
            st.code(st.session_state["sf_patched"], language="python")

        dl1, dl2, dl3 = st.columns(3)
        with dl1:
            st.download_button(
                "⬇ Download Patched File",
                st.session_state["sf_patched"],
                file_name=st.session_state["sf_name"],
                mime="text/x-python",
                use_container_width=True,
            )
        with dl2:
            if st.session_state["sf_diff"]:
                st.download_button(
                    "⬇ Download .patch File",
                    st.session_state["sf_diff"],
                    file_name=f"{st.session_state['sf_name']}.patch",
                    mime="text/plain",
                    use_container_width=True,
                )
        with dl3:
            fpath = st.session_state.get("sf_path")
            if fpath:
                if st.button("✅ Apply to File", use_container_width=True):
                    try:
                        with open(fpath, "w", encoding="utf-8") as fh:
                            fh.write(st.session_state["sf_patched"])
                        st.success(f"Patch applied to `{fpath}`")
                    except Exception as exc:
                        st.error(f"Failed: {exc}")
            else:
                st.caption("Download the patched file above to apply manually.")


# ── Repository Scan ───────────────────────────────────────────────────────────

elif page == "Repository Scan":
    st.title("Repository Compliance Scan")
    st.caption(
        "Scan an entire directory of Python agents for instrumentation gaps, "
        "generate patches, and export a governance compliance report."
    )

    repo_path = st.text_input("Repository path", placeholder="/path/to/agents/directory")
    path_valid = bool(repo_path) and os.path.isdir(repo_path)
    if repo_path and not path_valid:
        st.error(f"Directory not found: `{repo_path}`")

    opt1, opt2, opt3, opt4 = st.columns(4)
    with opt1:
        audit_only_opt = st.checkbox(
            "Audit only (no LLM)", value=False,
            help="Run AST analysis only — no patch generation, no API calls.",
        )
    with opt2:
        apply_opt = st.checkbox("Apply patches to source files", disabled=audit_only_opt)
    with opt3:
        save_opt = st.checkbox("Save .patch files alongside sources", disabled=audit_only_opt)
    with opt4:
        scan_instr = st.selectbox(
            "Instrumentation type",
            ["both", "otel_only", "opa_only", "observability"],
            key="scan_instr", disabled=audit_only_opt,
        )

    if path_valid:
        if not api_ok and not audit_only_opt:
            st.error("Configure `LLM_API_KEY` in `.env` to generate patches, or enable **Audit only** mode.")
        if st.button("Run Scan", type="primary", use_container_width=True,
                     disabled=(not api_ok and not audit_only_opt)):
            from scanner.repository_scanner import RepositoryScanner
            from scanner.report_generator import generate_compliance_report

            spinner_msg = (
                "Auditing repository (AST analysis only)..."
                if audit_only_opt
                else "Scanning repository — may take several minutes for large codebases..."
            )
            with st.spinner(spinner_msg):
                try:
                    scanner = RepositoryScanner(repo_path)
                    raw_report = scanner.run_scan(
                        apply=apply_opt,
                        save_patches=save_opt,
                        instrumentation_type=scan_instr,
                        audit_only=audit_only_opt,
                    )
                    enriched = generate_compliance_report(raw_report)
                    st.session_state["scan_report"]  = raw_report
                    st.session_state["scan_enriched"] = enriched
                except Exception as exc:
                    st.error(f"Scan failed: {exc}")

    if "scan_enriched" in st.session_state:
        report  = st.session_state["scan_report"]
        enriched = st.session_state["scan_enriched"]
        s  = enriched["summary"]
        gs = enriched["governance_score"]
        gp = enriched["instrumentation_gaps"]

        st.divider()
        st.subheader("Scan Summary")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Files Scanned",  s["files_scanned"])
        m2.metric("Compliant",      s["files_compliant"])
        m3.metric("Patched",        s["files_patched"])
        m4.metric("Failed",         s["files_failed"])

        total_tok = report.get("total_token_usage", {}).get("total_tokens", 0)
        st.caption(f"Total LLM tokens consumed: **{total_tok:,}**")

        # Compliance rate bar
        rate = s["compliance_rate_pct"]
        st.progress(rate / 100, text=f"Compliance rate: {rate}%")

        # Repository governance score
        st.subheader("Repository Governance Score")
        render_governance_score(gs, label="Repo Score")

        # Missing hooks breakdown
        st.subheader("Instrumentation Gap Breakdown")
        g1, g2, g3 = st.columns(3)
        g1.metric("Missing OTel",          gp["missing_otel_count"],          delta=None)
        g2.metric("Missing OPA",           gp["missing_opa_count"],           delta=None)
        g3.metric("Missing Feature Flags", gp["missing_feature_flags_count"], delta=None)

        # Risk summary
        st.info(enriched["risk_summary"])

        # File details
        st.subheader("File Results")
        STATUS_ICON = {
            "compliant":   "🟢",
            "patched":     "🟡",
            "needs_patch": "🔵",
            "no_change":   "⚪",
            "error":       "🔴",
        }
        for item in report.get("details", []):
            icon = STATUS_ICON.get(item["status"], "⚪")
            with st.expander(f"{icon} `{item['file']}` — **{item['status']}**"):
                if item.get("writes_detected"):
                    st.write("**Write ops:** "
                             + ", ".join(f"`{w}`" for w in item["writes_detected"]))
                if item["status"] in ("needs_patch", "patched", "no_change"):
                    gap_cols = st.columns(3)
                    gap_cols[0].caption(
                        ("✅" if item.get("has_otel") else "❌") + " OpenTelemetry"
                    )
                    gap_cols[1].caption(
                        ("✅" if item.get("has_opa") else "❌") + " OPA"
                    )
                    gap_cols[2].caption(
                        ("✅" if item.get("has_feature_flags") else "❌") + " Feature Flags"
                    )
                if item.get("tokens_used"):
                    st.caption(f"Tokens: {item['tokens_used'].get('total_tokens', 0):,}")
                if item.get("error"):
                    st.error(item["error"])

        # Exports
        st.divider()
        st.subheader("Export Reports")
        from scanner.report_generator import report_to_json, report_to_markdown

        dl_col1, dl_col2 = st.columns(2)
        with dl_col1:
            st.download_button(
                "⬇ Download JSON Report",
                report_to_json(enriched),
                file_name="awcp_compliance_report.json",
                mime="application/json",
                use_container_width=True,
            )
        with dl_col2:
            st.download_button(
                "⬇ Download Markdown Report",
                report_to_markdown(enriched),
                file_name="awcp_compliance_report.md",
                mime="text/markdown",
                use_container_width=True,
            )
