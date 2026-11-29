"""Examiner orchestrator: deterministic plan over the 6 read-only tools (ADR-008, ADR-027).

run(prompt, user, role):
 1. Guardrails: refuse SQL, actions and final determinations (no tool is called).
 2. Parse the scope: domain ("access-control domain" -> ACCESS), period ("previous month" ->
    the month before as_of_date), exception / issue / control IDs (regex), business unit.
 3. Fixed plan (each call is audited):
      get_scope_summary -> run_control_test for each active control of the domain
      -> top-N exceptions by risk_score (from the scope summary)
      -> get_exception + get_evidence for each requested exception
      -> get_remediation_status for each control and each linked issue
      -> search_policy for each control's policy, + critical escalation + human review
         (+ overdue remediation when an issue is overdue)
    No domain and no IDs -> a policy question: search_policy(prompt) only.
 4. Build the 11-section response from the tool outputs (template, always).
 5. Optional LLM: rewrites the wording only. Its text is validated like the template
    (headings, tags, citations, IDs, forbidden wording); if it fails, the template is used.
 6. "Human Review Required: YES ..." is always set by code. The summary row is PENDING_REVIEW.
The orchestrator writes nothing itself: the notebook writes result["audit_rows"] and
result["summary_row"] (store.py).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import date

from ..controls.logic import months_back
from ..monitoring import utc_now
from ..rag import allowed_classifications
from . import guardrails as g
from . import response as r

ANSWER_NOT_FOUND = "Not found in approved documents."
DONE_STATUSES = ("VALIDATED", "CLOSED")   # human-set statuses; the agent only reads them

LLM_SYSTEM_PROMPT = """You rewrite a compliance review draft so it reads clearly. Decision support only.
Rules:
1. Keep exactly the 11 headings, in the same order, each on its own line, as plain text (no #, no **).
2. Keep every bullet as a bullet ("- ") that starts with its tag: [FACT], [MODEL OUTPUT] or [RECOMMENDATION].
3. Keep every ID, number, date and citation exactly as written. Do not add, drop or change IDs or citations.
4. Use only facts from the draft and the tool results. Do not add new facts.
5. Never say that an issue was closed, approved or filed, and never make a final regulatory determination.
6. Output only the rewritten response, nothing else."""


def _short_hash(lineage_ref: str | None) -> str:
    """Shorten the sha256 in a lineage_ref for display: hash=0a1b2c3d4e5f…"""
    if not lineage_ref:
        return "n/a"
    return re.sub(r"hash=([0-9a-f]{12})[0-9a-f]+", r"hash=\1…", lineage_ref)


def _words(subtype: str | None) -> str:
    """'TERMINATED_WITH_ACCESS,UNAUTHORIZED_ROLE' -> 'terminated with access, unauthorized role'."""
    return ", ".join(s.strip().lower().replace("_", " ") for s in (subtype or "").split(",") if s.strip())


def _doc_of(policy_reference: str | None) -> str | None:
    m = re.match(r"^(POL-[A-Z0-9]{2,4}-\d{3})", policy_reference or "")
    return m.group(1) if m else None


def _rate(x) -> str:
    return "n/a" if x is None else f"{float(x):.4f}"


def _first_sentences(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", " ".join(text.split()))
    return " ".join(parts[:n])


def _unique(items):
    return list(dict.fromkeys(items))


# ----------------------------------------------------------------------------
# Scope parsing
# ----------------------------------------------------------------------------
def parse_scope(prompt: str, as_of: date, agent_cfg: dict, default_period: str) -> dict:
    """Domain, period, IDs and business unit from the prompt. Values are validated."""
    text = prompt.lower()
    domain, domain_phrase = None, None
    for d, phrases in agent_cfg["domain_phrases"].items():
        hit = next((p for p in phrases if p in text), None)
        if hit:
            domain, domain_phrase = g.validate_domain(d), hit
            break

    as_of_period = f"{as_of.year:04d}-{as_of.month:02d}"
    explicit = re.search(r"\b(\d{4}-\d{2})\b", prompt)
    if re.search(r"\b(previous|last|prior)\s+month\b", text):
        period, period_source = months_back(as_of_period, 1), "previous month of as_of_date"
    elif re.search(r"\b(this|current)\s+month\b", text):
        period, period_source = as_of_period, "month of as_of_date"
    elif explicit:
        period, period_source = g.validate_id("period", explicit.group(1)), "stated in the request"
    else:
        period, period_source = default_period, "default period (config)"

    # A business unit only counts when it is named as one ("Wealth business unit",
    # "business unit: Wealth"), so "compliance exceptions" does not select "Compliance".
    business_unit = None
    for bu in agent_cfg["business_units"]:
        name = re.escape(bu.lower())
        if re.search(rf"\b{name}\s+(business\s+unit|bu)\b|\b(business\s+unit|bu)\s*[:=]?\s*{name}\b", text):
            business_unit = bu
            break
    return {
        "domain": domain, "domain_phrase": domain_phrase,
        "period": period, "period_source": period_source, "as_of_date": as_of.isoformat(),
        "business_unit": business_unit,
        "exception_ids": _unique(re.findall(r"\bEXC-\d{5}\b", prompt)),
        "issue_ids": _unique(re.findall(r"\bISS-\d{3}\b", prompt)),
        "control_ids": _unique(re.findall(r"\bCTL-[A-Z]{3}-\d{3}\b", prompt)),
    }


# ----------------------------------------------------------------------------
# Orchestrator
# ----------------------------------------------------------------------------
class Examiner:
    def __init__(self, tools, cfg: dict, agent_cfg: dict, rag: dict, llm=None,
                 model_label: str = "template"):
        self.tools, self.cfg, self.agent_cfg, self.rag = tools, cfg, agent_cfg, rag
        self.llm, self.model_label = llm, model_label

    # --- audit + tool calls --------------------------------------------------
    def _audit(self, ctx: dict, tool: str, inputs: dict, output, status: str, started: float,
               error: str | None = None) -> None:
        payload = json.dumps(output, sort_keys=True, default=str)
        ctx["audit_rows"].append({
            "request_id": ctx["request_id"], "step_no": len(ctx["audit_rows"]) + 1,
            "user_name": ctx["user"], "role": ctx["role"], "prompt": ctx["prompt"],
            "tool_name": tool, "tool_input": json.dumps(inputs, sort_keys=True, default=str),
            "tool_output_hash": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            "latency_ms": int((time.perf_counter() - started) * 1000), "status": status,
            "error": error, "event_timestamp": utc_now(),
        })

    def _call(self, ctx: dict, tool: str, **inputs) -> dict:
        """Call one allowlisted tool, audit it, and never let an error stop the plan."""
        started = time.perf_counter()
        g.check_tool_allowed(tool)                       # PermissionError for anything else
        try:
            output = getattr(self.tools, tool)(**inputs)
            status = "OK" if output.get("found", True) else "NOT_FOUND"
            error = None
        except g.InvalidInput as exc:
            output, status, error = {"found": False, "error": str(exc)}, "INVALID_INPUT", str(exc)
        except Exception as exc:  # noqa: BLE001 — report it as a data gap, keep going
            error = f"{type(exc).__name__}: {exc}"[:300]
            output, status = {"found": False, "error": error}, "ERROR"
        self._audit(ctx, tool, inputs, output, status, started, error)
        ctx["calls"].append({"tool": tool, "inputs": inputs, "status": status, "output": output})
        return output

    # --- main entry ----------------------------------------------------------
    def run(self, prompt: str, user: str, role: str) -> dict:
        started = time.perf_counter()
        now = utc_now()
        request_id = f"REQ-{now:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
        ctx = {"request_id": request_id, "user": user, "role": role,
               "prompt": g.mask_text(prompt or ""), "audit_rows": [], "calls": []}
        self._audit(ctx, "request", {"prompt": ctx["prompt"]}, {}, "RECEIVED", started)

        refusal = g.check_request(prompt)
        if refusal is None and role not in self.rag["roles"]:
            refusal = {"category": "ROLE", "matched": role,
                       "message": f"Role {role!r} is not known, so no policy access can be given."}
        if refusal:
            self._audit(ctx, "guardrail", {"category": refusal["category"],
                                           "matched": refusal["matched"]}, refusal, "REFUSED", started)
            text = (f"{refusal['message']}\n\nHuman Review Required: YES — any action needs a named, "
                    "authorized human reviewer.")
            return self._result(ctx, "REFUSED", text, None, refusal=refusal, started=started)

        scope = parse_scope(prompt, self.cfg["as_of"], self.agent_cfg, self.cfg["period"])
        scope["role"], scope["allowed_classifications"] = role, allowed_classifications(self.rag, role)
        facts = self._execute_plan(ctx, scope, prompt)
        template = self._build_template(scope, facts, request_id)
        allowed_cites = {p["citation"] for p in facts["passages"]}
        known_ids = set(r.ID_RE.findall(json.dumps([c["output"] for c in ctx["calls"]], default=str)))
        problems = r.validate_response(template, allowed_cites, known_ids)
        if problems:  # a template problem is a bug: fail loudly, never show an unchecked text
            raise AssertionError(f"Template response failed validation: {problems}")

        text, generation, reason = template, "template", "llm not configured"
        if self.llm is not None:
            text, generation, reason = self._llm_rewrite(ctx, facts, template, allowed_cites, known_ids)
        text = r.set_human_review(text, self._human_review_bullets(facts))
        text = g.mask_text(text)
        return self._result(ctx, "COMPLETED", text, scope, facts=facts, generation=generation,
                            fallback_reason=reason, started=started)

    # --- the fixed plan --------------------------------------------------------
    def _execute_plan(self, ctx: dict, scope: dict, prompt: str) -> dict:
        role, period, domain = scope["role"], scope["period"], scope["domain"]
        facts = {"scope_summary": None, "tests": [], "inactive": [], "exceptions": {}, "evidence": {},
                 "not_found": [], "issues": {}, "passages": [], "exception_passages": {},
                 "control_info": {}, "tool_errors": []}
        policy_mode = not (domain or scope["exception_ids"] or scope["issue_ids"] or scope["control_ids"])
        facts["policy_mode"] = policy_mode
        if policy_mode:
            self._search(ctx, facts, prompt, role, None, self.agent_cfg["policy_hits"]["standard"])
            self._collect_errors(ctx, facts)
            return facts

        controls = list(scope["control_ids"])
        if domain:  # 1. scope summary, 2. stored test result of each active control
            summary = self._call(ctx, "get_scope_summary", period=period, domain=domain,
                                 business_unit=scope["business_unit"])
            facts["scope_summary"] = summary
            for c in summary.get("controls", []):
                facts["control_info"][c["control_id"]] = c
                if c["is_active"]:
                    controls.append(c["control_id"])
                else:
                    facts["inactive"].append(c)

        for exc_id in scope["exception_ids"]:  # 4. requested exceptions + their evidence
            exc = self._call(ctx, "get_exception", exception_id=exc_id)
            if not exc.get("found"):
                facts["not_found"].append(exc_id)
                continue
            facts["exceptions"][exc_id] = exc
            facts["evidence"][exc_id] = self._call(ctx, "get_evidence", exception_id=exc_id)
            controls.append(exc["control_id"])

        controls = _unique(controls)
        for control_id in controls:
            if control_id not in [t.get("control_id") for t in facts["tests"]]:
                test_period = period
                if not domain:  # no domain: test the period of the requested exception
                    test_period = next((e["period"] for e in facts["exceptions"].values()
                                        if e["control_id"] == control_id), period)
                test = self._call(ctx, "run_control_test", control_id=control_id, period=test_period)
                facts["tests"].append({**test, "control_id": control_id, "period": test_period})

        # 5. remediation: each control, then each linked / requested issue
        for control_id in controls:
            out = self._call(ctx, "get_remediation_status", control_id=control_id)
            for issue in out.get("issues", []):
                facts["issues"][issue["issue_id"]] = issue
        linked = [e["linked_issue_id"] for e in facts["exceptions"].values() if e.get("linked_issue_id")]
        for issue_id in _unique(linked + scope["issue_ids"]):
            out = self._call(ctx, "get_remediation_status", issue_id=issue_id)
            for issue in out.get("issues", []):
                facts["issues"][issue["issue_id"]] = issue
            if not out.get("found"):
                facts["not_found"].append(issue_id)

        # 6. policies: each control's own policy, each requested exception, then the standard ones
        names = {t["control_id"]: t.get("control_name") for t in facts["tests"]}
        refs = {cid: info.get("policy_reference") for cid, info in facts["control_info"].items()}
        for e in facts["exceptions"].values():
            names.setdefault(e["control_id"], e.get("control_name"))
            refs[e["control_id"]] = e.get("policy_reference")
        limits = self.agent_cfg["policy_hits"]
        for control_id in controls:
            if names.get(control_id):
                self._search(ctx, facts, f"{names[control_id]} requirements", role,
                             _doc_of(refs.get(control_id)), limits["control"])
        for exc_id, e in facts["exceptions"].items():  # the failed sub-rules, in words
            kept = self._search(ctx, facts, _words(e.get("exception_subtype")) or e["control_id"], role,
                                _doc_of(e.get("policy_reference")), limits["exception"])
            facts["exception_passages"][exc_id] = kept
        for question in self.agent_cfg["standard_policy_questions"]:
            self._search(ctx, facts, question, role, None, limits["standard"])
        if any(i.get("is_overdue") for i in facts["issues"].values()):
            self._search(ctx, facts, self.agent_cfg["overdue_policy_question"], role, None, limits["standard"])
        scope_gaps = (facts["scope_summary"] or {}).get("evidence_gaps") or []
        if scope_gaps or any(ev.get("gap_evidence_ids") for ev in facts["evidence"].values()):
            self._search(ctx, facts, self.agent_cfg["gap_policy_question"], role, None, limits["standard"])
        self._collect_errors(ctx, facts)
        return facts

    def _search(self, ctx, facts, question, role, doc_id, limit) -> list[dict]:
        """search_policy, keep the best `limit` passages (deduplicated). Returns those passages."""
        out = self._call(ctx, "search_policy", question=question, role=role, doc_id=doc_id)
        kept = []
        for p in out.get("passages", [])[:limit]:
            passage = {**p, "backend": out["backend"]}
            kept.append(passage)
            if p["chunk_id"] not in {x["chunk_id"] for x in facts["passages"]}:
                facts["passages"].append(passage)
        return kept

    @staticmethod
    def _collect_errors(ctx, facts) -> None:
        facts["tool_errors"] = [f"{c['tool']} {c['inputs']}: {c['output'].get('error')}"
                                for c in ctx["calls"] if c["status"] in ("ERROR", "INVALID_INPUT")]

    # --- the template ----------------------------------------------------------
    @staticmethod
    def _cite(facts: dict, doc_id: str, section: str) -> str:
        """' [POL-REM-005 v1.3 §4]' if that section was retrieved, else ''."""
        for p in facts["passages"]:
            if p["doc_id"] == doc_id and p["section"] == section:
                return f" [{p['citation']}]"
        return ""

    def _human_review_bullets(self, facts: dict) -> list[str]:
        return [f"[FACT] This summary is stored with human_review_status = PENDING_REVIEW. A named, "
                f"qualified reviewer records the decision (approved or rejected) and a reason"
                f"{self._cite(facts, 'POL-HRV-007', '3')}.",
                "[FACT] Examiner is read-only: it did not change any issue, exception, control or report."]

    def _build_template(self, scope: dict, facts: dict, request_id: str) -> str:
        S = {h: [] for h in r.HEADINGS}
        cite = lambda doc, sec: self._cite(facts, doc, sec)  # noqa: E731
        summary = facts["scope_summary"] or {}
        period = scope["period"]

        # 1. Scope
        if facts["policy_mode"]:
            S["Compliance Review Scope:"].append(
                "[FACT] Policy question: no control domain, period or ID was requested, so only the "
                "approved policy documents were searched.")
        else:
            dom = (f"{scope['domain']} (from \"{scope['domain_phrase']}\")" if scope["domain"]
                   else "not stated (derived from the requested IDs)")
            S["Compliance Review Scope:"].append(
                f"[FACT] Domain: {dom}. Period: {period} ({scope['period_source']} "
                f"{scope['as_of_date']}). Business unit: {scope['business_unit'] or 'all'}.")
            if scope["exception_ids"] or scope["issue_ids"]:
                S["Compliance Review Scope:"].append(
                    "[FACT] Requested IDs: " + ", ".join(scope["exception_ids"] + scope["issue_ids"]) + ".")
        S["Compliance Review Scope:"].append(
            f"[FACT] Role {scope['role']} (policy access: {', '.join(scope['allowed_classifications'])}). "
            f"Request {request_id}; read-only tools only.")

        # 2. Controls evaluated
        for t in facts["tests"]:
            if t.get("found"):
                S["Controls Evaluated:"].append(
                    f"[FACT] {t['control_id']} {t['control_name']}: {t['test_status']} for {t['period']} — "
                    f"population {t['population_count']}, exceptions {t['exception_count']}, rate "
                    f"{_rate(t['exception_rate'])} vs threshold {_rate(t['threshold'])} "
                    f"(stored test run {t['test_run_id']}, rule {t['rule_version']}).")
            else:
                S["Controls Evaluated:"].append(
                    f"[FACT] {t['control_id']}: no stored test result for {t['period']}.")
        for c in facts["inactive"]:
            S["Controls Evaluated:"].append(
                f"[FACT] {c['control_id']} {c['control_name']}: not evaluated (inactive in the control catalogue).")
        if not S["Controls Evaluated:"]:
            S["Controls Evaluated:"].append("[FACT] No control is in the scope of this request.")

        # 3. Key findings
        K = S["Key Compliance Findings:"]
        found_tests = [t for t in facts["tests"] if t.get("found")]
        if found_tests:
            failed = [t["control_id"] for t in found_tests if t["test_status"] == "FAIL"]
            K.append(f"[FACT] {len(failed)} of {len(found_tests)} evaluated controls failed"
                     + (f": {', '.join(failed)}." if failed else "."))
        if summary.get("found"):
            sev = ", ".join(f"{k} {v}" for k, v in sorted(summary["by_severity"].items()))
            K.append(f"[FACT] {summary['exception_count']} exceptions in {scope['domain']} for {period} "
                     f"(by severity: {sev or 'none'}); repeat exceptions: {summary['repeat_count']}.")
            K.append(f"[MODEL OUTPUT] Exceptions in the High or Critical risk band: {summary['high_risk_count']}.")
            overdue = summary["overdue_issues"]
            K.append(f"[FACT] Overdue remediation issues in the domain: {len(overdue)}"
                     + (" (" + ", ".join(f"{i['issue_id']} {i['days_overdue']} days" for i in overdue) + ")."
                        if overdue else "."))
            K.append(f"[FACT] Evidence GAP rows in scope: {len(summary['evidence_gaps'])}.")
        for exc_id, e in facts["exceptions"].items():
            K.append(f"[FACT] {exc_id} ({e['control_id']}, {e['exception_subtype']}): severity "
                     f"{e['severity']}, status {e['status']}, repeat count {e['repeat_count_12m']}, "
                     f"evidence completeness {float(e['evidence_completeness'] or 0):.0%}.")
        for missing in facts["not_found"]:
            K.append(f"[FACT] {missing} was not found in the Examiner data. No data is reported for it.")
        if facts["policy_mode"]:
            K.append(f"[FACT] {len(facts['passages'])} approved policy passages match the question."
                     if facts["passages"] else f"[FACT] {ANSWER_NOT_FOUND}")

        # 4. Highest-risk exceptions (severity = rule result; risk = model output, kept apart)
        top = summary.get("top_exceptions") or [
            {**e, "recommended_priority": e.get("recommended_priority")} for e in facts["exceptions"].values()]
        for i, e in enumerate(top, 1):
            p = e.get("ml_probability")
            S["Highest-Risk Exceptions:"].append(
                f"[MODEL OUTPUT] {i}. {e['exception_id']}: risk score {e['risk_score']}, "
                f"{e['risk_band']} band, priority {e.get('recommended_priority') or 'n/a'}"
                + (f" (p_confirm {float(p):.3f})" if p is not None else "") + ". "
                f"[FACT] Severity {e['severity']}, {e['control_id']} {e['exception_subtype']}, "
                f"entity {e['entity_id']}, {e['business_unit']}, status {e['status']}"
                + (f", linked issue {e['linked_issue_id']}" if e.get("linked_issue_id") else "") + ".")
        if top:
            S["Highest-Risk Exceptions:"].append(
                "[FACT] Severity comes from the control rule. Risk score, band and priority are model "
                "outputs that only rank the review work.")
        else:
            S["Highest-Risk Exceptions:"].append("[FACT] No exceptions are in the scope of this request.")

        # 5. Evidence summary
        E = S["Evidence Summary:"]
        for exc_id, ev in facts["evidence"].items():
            if not ev.get("found"):
                E.append(f"[FACT] {exc_id}: no evidence rows were found.")
                continue
            rows = ev["evidence"]
            present = sum(1 for x in rows if x["evidence_type"] != "GAP")
            E.append(f"[FACT] {exc_id}: {len(rows)} evidence rows; completeness "
                     f"{float(ev['evidence_completeness'] or 0):.4f} ({present} of {len(rows)} expected items present).")
            for x in rows:
                if x["evidence_type"] == "GAP":
                    E.append(f"[FACT] {x['evidence_id']} GAP {x['evidence_item']}: {x['evidence_summary']}")
                else:
                    E.append(f"[FACT] {x['evidence_id']} {x['evidence_type']} {x['evidence_item']}: "
                             f"{x['source_table']} {x['source_record_id']}. {x['evidence_summary']}. "
                             f"Expected: {x['expected_condition']} Actual: {x['actual_condition']}. "
                             f"Lineage: {_short_hash(x['lineage_ref'])}.")
            E.append("[FACT] The rendered control logic (SQL) and rule version are stored on each evidence "
                     "row, so the test can be re-performed.")
        for missing in [m for m in facts["not_found"] if m.startswith("EXC-")]:
            E.append(f"[FACT] {missing}: no evidence, because the exception was not found.")
        if not E:
            E.append("[FACT] No specific exception was requested, so no evidence pack was opened.")

        # 6. Applicable policy requirements
        P = S["Applicable Policy Requirements:"]
        for cid, info in facts["control_info"].items():
            if info.get("is_active") and info.get("policy_reference"):
                P.append(f"[FACT] {cid} applies {info['policy_reference']} (control catalogue).")
        for p in facts["passages"]:
            P.append(f"[FACT] {p['title']} §{p['section']} {p['section_heading']}: "
                     f"{_first_sentences(p['text'])} [{p['citation']}]")
        if not facts["passages"]:
            P.append(f"[FACT] {ANSWER_NOT_FOUND}")

        # 7. Remediation status
        R = S["Remediation Status:"]
        for issue in sorted(facts["issues"].values(), key=lambda i: i["issue_id"]):
            state = (f"OVERDUE by {issue['days_overdue']} days" if issue["is_overdue"] else
                     "done (status set by a human)" if issue["issue_status"] in DONE_STATUSES else "not overdue")
            links = ", ".join(x["exception_id"] for x in issue.get("linked_exceptions") or [])
            R.append(f"[FACT] {issue['issue_id']} ({issue['control_id']}) \"{issue['issue_title']}\": owner "
                     f"{issue['issue_owner']}, status {issue['issue_status']}, target "
                     f"{issue['target_remediation_date']}, {state}, validation {issue['validation_status']}"
                     + (f"; linked exceptions {links}" if links else "") + ".")
        overdue_ids = [i["issue_id"] for i in facts["issues"].values() if i["is_overdue"]]
        if facts["issues"]:
            R.append("[FACT] Overdue remediation items: " + (", ".join(sorted(overdue_ids)) if overdue_ids else "none") + ".")
        else:
            R.append("[FACT] No remediation issues are in the scope of this request.")

        # 8. Data or evidence gaps (every GAP row, plus anything that could not be read)
        G = S["Data or Evidence Gaps:"]
        gaps = {x["evidence_id"]: x for x in summary.get("evidence_gaps") or []}
        for ev in facts["evidence"].values():
            for x in ev.get("evidence") or []:
                if x["evidence_type"] == "GAP":
                    gaps.setdefault(x["evidence_id"], x)
        for gid, x in sorted(gaps.items()):
            G.append(f"[FACT] {gid} ({x['exception_id']}, {x['control_id']}): {x['evidence_item']} is missing. "
                     f"Expected: {x['expected_condition']}")
        for missing in facts["not_found"]:
            G.append(f"[FACT] {missing} was not found, so nothing is reported for it.")
        for t in facts["tests"]:
            if not t.get("found"):
                G.append(f"[FACT] {t['control_id']} has no stored test result for {t['period']}.")
        unscored = [e["exception_id"] for e in top if e.get("risk_score") is None]
        if unscored:
            G.append(f"[FACT] No risk score yet for: {', '.join(unscored)}.")
        for err in facts["tool_errors"]:
            G.append(f"[FACT] A tool call failed and its data is missing: {err}")
        if not G:
            G.append("[FACT] No evidence gaps were found in the scope.")

        # 9. Recommended follow-up (rules; every action is for a human)
        F = S["Recommended Compliance Follow-Up:"]
        for exc_id, e in facts["exceptions"].items():
            own = facts["exception_passages"].get(exc_id) or []
            policy_cite = f" [{own[0]['citation']}]" if own else ""
            F.append(f"[RECOMMENDATION] Reviewer to confirm {exc_id} and ask the control owner ({e['owner']}) "
                     f"to act on {e['control_id']}: {e['remediation_action']}{policy_cite}.")
            if e["severity"] == "CRITICAL":
                F.append(f"[RECOMMENDATION] Escalate {exc_id} (CRITICAL) to the Chief Compliance Officer "
                         f"within 24 hours, with the available and the missing evidence{cite('POL-REM-005', '4')}.")
            issue = facts["issues"].get(e.get("linked_issue_id") or "")
            if issue and issue["is_overdue"]:
                F.append(f"[RECOMMENDATION] {exc_id} is linked to overdue issue {issue['issue_id']}: also report "
                         f"it to the senior management risk committee{cite('POL-REM-005', '4')}.")
        for gid, x in sorted(gaps.items()):
            F.append(f"[RECOMMENDATION] Obtain the missing {x['evidence_item']} for {x['exception_id']} ({gid}), "
                     f"or record why it does not exist; do not fill the gap with assumptions"
                     f"{cite('POL-HRV-007', '6')}.")
        for issue_id in sorted(overdue_ids):
            issue = facts["issues"][issue_id]
            F.append(f"[RECOMMENDATION] Ask the owner of {issue_id} ({issue['issue_owner']}) for a revised "
                     f"remediation plan within 5 business days{cite('POL-REM-005', '5')}.")
        others = [e["exception_id"] for e in top
                  if e.get("risk_band") in ("High", "Critical") and e["exception_id"] not in facts["exceptions"]]
        if others:
            F.append(f"[RECOMMENDATION] Review the other High or Critical band exceptions next: {', '.join(others)}.")
        F.append(f"[RECOMMENDATION] A named compliance reviewer approves or rejects this summary before "
                 f"any action{cite('POL-HRV-007', '3')}.")

        # 10. Human review: set by code (set_human_review), bullets added here too for validation
        S["Human Review Required:"] = self._human_review_bullets(facts)

        # 11. Sources
        for p in facts["passages"]:
            S["Sources and Citations:"].append(
                f"[FACT] [{p['citation']}] {p['title']}, §{p['section']} {p['section_heading']} "
                f"({p['access_classification']}, effective {p['effective_date']}); retrieved by {p['backend']}.")
        if not facts["policy_mode"]:
            versions = _unique(e.get("model_or_rule_version") for e in facts["exceptions"].values()
                               if e.get("model_or_rule_version"))
            S["Sources and Citations:"].append(
                "[FACT] Data: gold.gold_control_test_results, gold.gold_compliance_exceptions, "
                "gold.gold_compliance_evidence, ml.exception_risk_scores"
                + (f" ({', '.join(versions)})" if versions else "")
                + ", silver.silver_compliance_issues, silver.silver_control_catalogue.")
        S["Sources and Citations:"].append(
            f"[FACT] Every tool call of request {request_id} is in monitoring.agent_audit_log.")
        return r.render(S)

    # --- optional LLM rewrite --------------------------------------------------------
    def _llm_rewrite(self, ctx, facts, template, allowed_cites, known_ids):
        started = time.perf_counter()
        compact = json.dumps([{"tool": c["tool"], "output": _compact(c["output"])} for c in ctx["calls"]],
                             default=str)[:15000]
        messages = [{"role": "system", "content": LLM_SYSTEM_PROMPT},
                    {"role": "user", "content": f"Tool results (JSON):\n{compact}\n\nDraft response:\n{template}"}]
        required = set(r.ID_RE.findall(template))
        try:
            text = r.normalize_headings(self.llm(messages).strip())   # "## Heading:" -> "Heading:"
            text = r.set_human_review(text, self._human_review_bullets(facts))
            problems = r.validate_response(text, allowed_cites, known_ids, required)
        except Exception as exc:  # noqa: BLE001
            problems, text = [f"llm unavailable: {type(exc).__name__}: {exc}"[:300]], None
        status = "OK" if not problems else "REJECTED"
        self._audit(ctx, "llm_narrative", {"model": self.model_label},
                    {"problems": problems}, status, started, "; ".join(problems)[:300] or None)
        if problems:
            return template, "template", "llm rewrite rejected: " + "; ".join(problems)[:300]
        return text, "llm", None

    # --- result -------------------------------------------------------------------
    def _result(self, ctx, status, text, scope, facts=None, refusal=None, generation="none",
                fallback_reason=None, started=None) -> dict:
        latency = int((time.perf_counter() - started) * 1000)
        self._audit(ctx, "response", {"status": status, "generation": generation},
                    {"text": text}, status, started)
        citations = _unique(p["citation"] for p in (facts or {}).get("passages", []))
        result = {"request_id": ctx["request_id"], "status": status, "response_text": text,
                  "scope": scope, "refusal": refusal, "generation": generation,
                  "fallback_reason": fallback_reason, "citations": citations,
                  "passages": (facts or {}).get("passages", []), "calls": ctx["calls"],
                  "audit_rows": ctx["audit_rows"], "latency_ms": latency, "summary_row": None}
        if status == "COMPLETED":
            result["summary_row"] = self._summary_row(ctx, scope, text, citations, generation)
        return result

    def _summary_row(self, ctx, scope, text, citations, generation) -> dict:
        sec = lambda h: r.section_text(text, h)  # noqa: E731
        return {
            "summary_id": "SUM-" + ctx["request_id"][4:], "request_id": ctx["request_id"],
            "requested_by": ctx["user"], "review_scope": json.dumps(scope, default=str),
            "controls_evaluated": sec("Controls Evaluated:"), "key_findings": sec("Key Compliance Findings:"),
            "high_risk_exceptions": sec("Highest-Risk Exceptions:"), "evidence_summary": sec("Evidence Summary:"),
            "applicable_policies": sec("Applicable Policy Requirements:"),
            "remediation_status": sec("Remediation Status:"), "evidence_gaps": sec("Data or Evidence Gaps:"),
            "recommended_follow_up": sec("Recommended Compliance Follow-Up:"),
            "human_review_status": "PENDING_REVIEW", "reviewer": None, "reviewed_at": None,
            "review_comment": None, "citations": citations,
            "model_version": f"orchestrator-{self.agent_cfg['orchestrator_version']} + "
                             f"{self.model_label if generation == 'llm' else 'template'}",
            "generation": generation, "generated_at": utc_now(), "full_response_text": text,
        }


def _compact(output):
    """Tool output without the long fields (rendered SQL, passage text) for the LLM prompt."""
    if isinstance(output, dict):
        return {k: _compact(v) for k, v in output.items() if k not in ("control_logic_applied", "text")}
    if isinstance(output, list):
        return [_compact(v) for v in output]
    return output
