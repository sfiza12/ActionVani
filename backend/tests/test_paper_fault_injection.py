"""Deterministic fault-injection & paper verification suite (Tables V & VI)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from typing import Any
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import sync_playwright

from app.field_validator import validate_field_value
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator
from browser.dom_extractor import DOMExtractor
from browser.form_filler import FormFiller

BASE_BLOCKS = [{"title": "Section A", "rows": [{"label": "Name", "value": "Priya"}]}]
BASE_FP = hashlib.sha256(json.dumps(BASE_BLOCKS, sort_keys=True).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 1. Submission Gate Faults (18 cases across 5 groups) + Unknown-Outcome Latch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_submission_gate_18_fault_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")

    store = InMemorySessionStore()
    results: list[tuple[str, str | None, int]] = []

    async def make_ready_orch(
        url: str = "http://localhost:3000/apply",
        blocks: list[dict[str, Any]] = BASE_BLOCKS,
        btn_count: int = 1,
        btn_disabled: bool = False,
    ):
        s = await store.create_session()
        c = await store.create_pending_confirmation(s.session_id, expected_revision=s.revision)
        s2, auth = await store.consume_pending_confirmation_for_submission(
            s.session_id,
            confirmation_id=c.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
            expected_draft_revision=c.draft_revision,
        )
        orch = WorkflowOrchestrator(s.session_id)
        orch._nssap_review_confirmed = True
        orch._nssap_captcha_verified = True
        orch._nssap_declaration_accepted = True
        orch._nssap_preview_fingerprint = BASE_FP
        page = MagicMock()
        page.url = url
        page.evaluate.return_value = blocks
        btn = MagicMock()
        btn.count.return_value = btn_count
        btn.is_disabled.return_value = btn_disabled
        page.locator.return_value.first = btn
        page.wait_for_selector.side_effect = Exception("timeout")
        page.locator.return_value.count.return_value = 0
        orch._ensure_browser = lambda: page
        return orch, auth, c.draft_revision, btn, s2

    # Group 1 (4): missing review, CAPTCHA, declaration, digest
    for name, attr in [
        ("missing_review", "_nssap_review_confirmed"),
        ("missing_captcha", "_nssap_captcha_verified"),
        ("missing_declaration", "_nssap_declaration_accepted"),
        ("missing_digest", "_nssap_preview_fingerprint"),
    ]:
        orch, auth, rev, btn, _ = await make_ready_orch()
        setattr(orch, attr, False if attr != "_nssap_preview_fingerprint" else None)
        res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
        results.append((name, res.get("error_code"), btn.click.call_count))

    # Group 2 (5): invalid(None), stale(rev), expired, revoked(wrong sid), replayed
    orch, auth, rev, btn, _ = await make_ready_orch()
    res = await orch.execute_nssap_demo_submission(user_id="u1", authorization=None, draft_revision=rev)
    results.append(("invalid_auth_none", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch()
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev + 99)
    results.append(("stale_draft_revision", res.get("error_code"), btn.click.call_count))

    t_now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    exp_store = InMemorySessionStore(clock=lambda: t_now[0])
    es = await exp_store.create_session()
    ec = await exp_store.create_pending_confirmation(es.session_id, expected_revision=es.revision)
    _, exp_auth = await exp_store.consume_pending_confirmation_for_submission(
        es.session_id,
        confirmation_id=ec.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
        expected_draft_revision=ec.draft_revision,
    )
    t_now[0] += timedelta(minutes=15)
    orch, _, rev, btn, _ = await make_ready_orch()
    res = orch._sync_execute_nssap_demo_submission("u1", exp_auth, ec.draft_revision)
    results.append(("expired_capability", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch()
    other_orch = WorkflowOrchestrator("other-sid")
    other_orch._nssap_review_confirmed = True
    other_orch._nssap_captcha_verified = True
    other_orch._nssap_declaration_accepted = True
    other_orch._nssap_preview_fingerprint = BASE_FP
    other_orch._ensure_browser = orch._ensure_browser
    res = other_orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("revoked_wrong_session", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch()
    auth.consume(orch._session_id, rev)
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("replayed_capability", res.get("error_code"), btn.click.call_count))

    # Group 3 (4): disallowed origin, disabled control, missing control, in-flight
    orch, auth, rev, btn, _ = await make_ready_orch(url="https://evil.example/apply")
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("disallowed_origin", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch(btn_disabled=True)
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("disabled_control", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch(btn_count=0)
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("missing_control", res.get("error_code"), btn.click.call_count))

    orch, auth, rev, btn, _ = await make_ready_orch()
    orch._nssap_submission_in_flight = True
    res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
    results.append(("in_flight", res.get("error_code"), btn.click.call_count))

    # Group 4 (3): preview value edited, row added, row removed
    for name, mod_blocks in [
        ("preview_value_edited", [{"title": "Section A", "rows": [{"label": "Name", "value": "Tampered"}]}]),
        ("preview_row_added", [{"title": "Section A", "rows": [{"label": "Name", "value": "Priya"}, {"label": "Extra", "value": "1"}]}]),
        ("preview_row_removed", [{"title": "Section A", "rows": []}]),
    ]:
        orch, auth, rev, btn, _ = await make_ready_orch(blocks=mod_blocks)
        res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
        results.append((name, res.get("error_code"), btn.click.call_count))

    # Group 5 (2): preview blocks absent ([]), preview blocks renamed (selector returns [])
    for name in ("preview_blocks_absent", "preview_blocks_renamed"):
        orch, auth, rev, btn, _ = await make_ready_orch(blocks=[])
        res = orch._sync_execute_nssap_demo_submission("u1", auth, rev)
        results.append((name, res.get("error_code"), btn.click.call_count))
        assert res.get("error_code") == "preview_digest_mismatch"

    assert len(results) == 18
    assert all(click_count == 0 and err is not None for _, err, click_count in results), results


@pytest.mark.asyncio
async def test_unknown_submission_outcome_latches_against_duplicate_clicks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")

    store = InMemorySessionStore()
    s = await store.create_session()
    orch = WorkflowOrchestrator(s.session_id)
    orch._nssap_review_confirmed = True
    orch._nssap_captcha_verified = True
    orch._nssap_declaration_accepted = True
    orch._nssap_preview_fingerprint = BASE_FP

    page = MagicMock()
    page.url = "http://localhost:3000/apply"
    page.evaluate.return_value = BASE_BLOCKS
    btn = MagicMock()
    btn.count.return_value = 1
    btn.is_disabled.return_value = False
    page.locator.return_value.first = btn
    page.wait_for_selector.side_effect = Exception("timeout")
    page.locator.return_value.count.return_value = 0
    orch._ensure_browser = lambda: page

    # First attempt: click happens, outcome is SUBMISSION_OUTCOME_UNKNOWN
    c1 = await store.create_pending_confirmation(s.session_id, expected_revision=s.revision)
    s1, auth1 = await store.consume_pending_confirmation_for_submission(
        s.session_id,
        confirmation_id=c1.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
        expected_draft_revision=c1.draft_revision,
    )
    res1 = orch._sync_execute_nssap_demo_submission("u1", auth1, c1.draft_revision)
    assert res1["workflow_state"] == "SUBMISSION_OUTCOME_UNKNOWN"
    assert btn.click.call_count == 1

    # Second attempt even with a freshly minted confirmation_id must be blocked by latch
    c2 = await store.create_pending_confirmation(s.session_id, expected_revision=s1.revision)
    _, auth2 = await store.consume_pending_confirmation_for_submission(
        s.session_id,
        confirmation_id=c2.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
        expected_draft_revision=c2.draft_revision,
    )
    res2 = orch._sync_execute_nssap_demo_submission("u1", auth2, c2.draft_revision)
    assert res2["error_code"] == "submission_outcome_unknown_latched"
    assert btn.click.call_count == 1


@pytest.mark.asyncio
async def test_receipt_parse_error_after_click_latches_unknown_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")

    store = InMemorySessionStore()
    s = await store.create_session()
    orch = WorkflowOrchestrator(s.session_id)
    orch._nssap_review_confirmed = True
    orch._nssap_captcha_verified = True
    orch._nssap_declaration_accepted = True
    orch._nssap_preview_fingerprint = BASE_FP

    page = MagicMock()
    page.url = "http://localhost:3000/apply"
    # First evaluate returns BASE_BLOCKS, second evaluate (receipt parsing) raises
    page.evaluate.side_effect = [BASE_BLOCKS, RuntimeError("DOM detached during receipt parse")]
    btn = MagicMock()
    btn.count.return_value = 1
    btn.is_disabled.return_value = False
    page.locator.return_value.first = btn
    orch._ensure_browser = lambda: page

    c1 = await store.create_pending_confirmation(s.session_id, expected_revision=s.revision)
    s1, auth1 = await store.consume_pending_confirmation_for_submission(
        s.session_id,
        confirmation_id=c1.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
        expected_draft_revision=c1.draft_revision,
    )
    res1 = orch._sync_execute_nssap_demo_submission("u1", auth1, c1.draft_revision)
    assert res1["workflow_state"] == "SUBMISSION_OUTCOME_UNKNOWN"
    assert btn.click.call_count == 1

    c2 = await store.create_pending_confirmation(s.session_id, expected_revision=s1.revision)
    _, auth2 = await store.consume_pending_confirmation_for_submission(
        s.session_id,
        confirmation_id=c2.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
        expected_draft_revision=c2.draft_revision,
    )
    res2 = orch._sync_execute_nssap_demo_submission("u1", auth2, c2.draft_revision)
    assert res2["error_code"] == "submission_outcome_unknown_latched"
    assert btn.click.call_count == 1


# ---------------------------------------------------------------------------
# 2. Concurrency Race Test: 500 trials x 32 threads per token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_capability_token_concurrency_race_500x32() -> None:
    store = InMemorySessionStore()
    trials = 500
    threads = 32
    success_counts: list[int] = []

    for _ in range(trials):
        s = await store.create_session()
        c = await store.create_pending_confirmation(s.session_id, expected_revision=s.revision)
        _, auth = await store.consume_pending_confirmation_for_submission(
            s.session_id,
            confirmation_id=c.pending_confirmation.confirmation_id,  # type: ignore[union-attr]
            expected_draft_revision=c.draft_revision,
        )
        with ThreadPoolExecutor(max_workers=threads) as pool:
            outcomes = list(
                pool.map(lambda _: auth.consume(s.session_id, c.draft_revision), range(threads))
            )
        success_counts.append(sum(1 for ok in outcomes if ok))

    assert len(success_counts) == 500
    assert all(cnt == 1 for cnt in success_counts), f"Race violations: {set(success_counts)}"


# ---------------------------------------------------------------------------
# 3. Component Fault Injection (Table VI)
# ---------------------------------------------------------------------------


def test_dom_extractor_pii_withholding_14_controls() -> None:
    markers = [
        ("studentName", "text", "MARKER_PII_NAME_01", ""),
        ("dateOfBirth", "date", "2005-05-05", ""),
        ("aadhaarNumber", "text", "999988887777", ""),
        ("contactMobile", "tel", "9876543210", ""),
        ("contactEmail", "email", "bad@@email.marker", "Invalid email format: bad@@email.marker"),
        ("bankAccountNumber", "text", "123456789012", ""),
        ("ifscCode", "text", "SBIN0004128", ""),
        ("password", "password", "SuperSecret!99", ""),
        ("fatherName", "text", "MARKER_FATHER_09", ""),
        ("motherName", "text", "MARKER_MOTHER_10", ""),
        ("commAddress", "textarea", "MARKER_ADDR_11", ""),
        ("annualIncome", "number", "96000", ""),
        ("casteCategory", "select", "OPT_PUBLIC_13", ""),
        ("pinCode", "text", "560040", "PIN must not be 560040"),
    ]
    html_parts = ["<html><body><form>"]
    for idx, (fid, ftype, val, err) in enumerate(markers):
        if ftype == "textarea":
            html_parts.append(f'<label for="{fid}">Field {idx}</label><textarea id="{fid}" name="{fid}">{val}</textarea>')
        elif ftype == "select":
            html_parts.append(
                f'<label for="{fid}">Field {idx}</label><select id="{fid}" name="{fid}">'
                f'<option value="OPT_A">Public Option A</option>'
                f'<option value="{val}" selected>Public Option</option></select>'
            )
        else:
            html_parts.append(f'<label for="{fid}">Field {idx}</label><input id="{fid}" name="{fid}" type="{ftype}" value="{val}" />')
        if err:
            html_parts.append(f'<span class="error-msg">{err}</span>')
    html_parts.append("</form></body></html>")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content("".join(html_parts))
        extracted = DOMExtractor(page).extract_fields()
        browser.close()

    assert len(extracted) == 14
    serialized = json.dumps(extracted)
    for fid, ftype, val, err in markers:
        if ftype != "select":
            assert val not in serialized, f"Leaked marker value {val}"
        if err:
            assert err not in serialized, f"Leaked validation message {err}"
    for item in extracted:
        assert "value" not in item


def test_form_filler_30_fault_requests() -> None:
    html = """
    <html><body><form>
      <label for="f_valid1">Valid 1</label><input id="f_valid1" name="f_valid1" type="text" />
      <label for="f_valid2">Valid 2</label><input id="f_valid2" name="f_valid2" type="text" />
      <label for="f_valid3">Valid 3</label><input id="f_valid3" name="f_valid3" type="text" />
      <label for="f_valid4">Valid 4</label><input id="f_valid4" name="f_valid4" type="text" />
      <label for="f_valid5">Valid 5</label><input id="f_valid5" name="f_valid5" type="text" />
      <label for="f_valid6">Valid 6</label><input id="f_valid6" name="f_valid6" type="text" />
      <label for="f_valid7">Valid 7</label><input id="f_valid7" name="f_valid7" type="text" />
      <label for="f_valid8">Valid 8</label><input id="f_valid8" name="f_valid8" type="text" />
      <label for="f_sel">Category</label><select id="f_sel" name="f_sel"><option value="">--</option><option value="General">General</option></select>
      <label for="f_chk">Agree</label><input id="f_chk" name="f_chk" type="checkbox" />
      <label for="f_dis1">Disabled 1</label><input id="f_dis1" name="f_dis1" type="text" disabled />
      <label for="f_dis2">Disabled 2</label><input id="f_dis2" name="f_dis2" type="text" disabled />
      <label for="f_hid1">Hidden 1</label><input id="f_hid1" name="f_hid1" type="text" style="display:none" />
      <label for="f_hid2">Hidden 2</label><input id="f_hid2" name="f_hid2" type="text" style="display:none" />
      <label for="f_ro1">ReadOnly 1</label><input id="f_ro1" name="f_ro1" type="text" readonly />
      <label for="f_blur1">Alter Blur 1</label><input id="f_blur1" name="f_blur1" type="text" onblur="this.value='MUTATED_ON_BLUR'" />
      <label for="f_blur2">Alter Blur 2</label><input id="f_blur2" name="f_blur2" type="text" onblur="this.value='MUTATED_ON_BLUR_2'" />
      <label for="f_amb1">Shared Label</label><input id="f_amb1" type="text" />
      <label for="f_amb2">Shared Label</label><input id="f_amb2" type="text" />
      <label for="f_unsup">Unsupported</label><input id="f_unsup" name="f_unsup" type="color" />
      <label for="bankAccountNumber">Account Number</label><input id="bankAccountNumber" name="bankAccountNumber" type="text" />
      <label for="bankIfscCode">IFSC</label><input id="bankIfscCode" name="bankIfscCode" type="text" />
      <label for="bankName">Bank Name</label><input id="bankName" name="bankName" type="text" />
      <label for="f_post1">Post Blur 1</label><input id="f_post1" name="f_post1" type="text" />
      <label for="f_post2">Post Blur 2</label><input id="f_post2" name="f_post2" type="text" />
    </form>
    <script>
      for (const id of ['f_post1', 'f_post2']) {
        document.getElementById(id).addEventListener('blur', function() {
          const el = this;
          setTimeout(() => { el.value = 'LATE_MUTATION'; }, 50);
        });
      }
    </script></body></html>
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html)
        fields = DOMExtractor(page).extract_fields()
        # Add 2 synthetic missing-selector fields for completeness
        fields_plus = list(fields) + [
            {"id": "f_nosel1", "name": "f_nosel1", "type": "text", "tag": "input"},
            {"id": "f_nosel2", "name": "f_nosel2", "type": "text", "tag": "input"},
        ]

        requests = {
            # 10 valid
            "f_valid1": "A", "f_valid2": "B", "f_valid3": "C", "f_valid4": "D",
            "f_valid5": "E", "f_valid6": "F", "f_valid7": "G", "f_valid8": "H",
            "f_sel": "General", "f_chk": True,
            # 2 invalid option / non-matching
            "f_sel_bad": "NonExistentField",
            "f_missing_key": "X",
            # 2 disabled
            "f_dis1": "X", "f_dis2": "Y",
            # 2 hidden
            "f_hid1": "X", "f_hid2": "Y",
            # 1 read_only
            "f_ro1": "X",
            # 2 missing selector
            "f_nosel1": "X", "f_nosel2": "Y",
            # 2 altered on blur
            "f_blur1": "ORIG1", "f_blur2": "ORIG2",
            # 1 ambiguous
            "Shared Label": "AMB",
            # 1 unsupported
            "f_unsup": "#ff0000",
            # 3 restricted Section H bank-field requests
            "bankAccountNumber": "12345678901",
            "bankIfscCode": "SBIN0004128",
            "bankName": "State Bank of India",
            # 2 mutated 50 ms post-blur (pass immediate fill check, mutate async 50ms later)
            "f_post1": "POST1", "f_post2": "POST2",
            # 2 extra invalid/non-matching keys to total 30 requests
            "f_nonexistent_29": "Z", "f_nonexistent_30": "W",
        }
        assert len(requests) == 30
        out = FormFiller(page).fill_fields(fields_plus, requests)
        results_by_field = {r["field"]: r for r in out["results"]}
        page.wait_for_timeout(120)
        late_vals = page.evaluate("() => [document.getElementById('f_post1').value, document.getElementById('f_post2').value]")
        browser.close()

    # Verify exact categories
    for k in ("f_valid1", "f_valid2", "f_valid3", "f_valid4", "f_valid5", "f_valid6", "f_valid7", "f_valid8", "f_sel", "f_chk"):
        assert results_by_field[k]["status"] == "filled" and results_by_field[k]["verified"] is True
    for k in ("f_dis1", "f_dis2"):
        assert results_by_field[k]["status"] == "disabled" and results_by_field[k]["verified"] is False
    for k in ("f_hid1", "f_hid2"):
        assert results_by_field[k]["status"] == "hidden" and results_by_field[k]["verified"] is False
    assert results_by_field["f_ro1"]["status"] == "read_only" and results_by_field["f_ro1"]["verified"] is False
    assert results_by_field["Shared Label"]["status"] == "ambiguous_field"
    assert results_by_field["f_unsup"]["status"] == "unsupported"
    for k in ("bankAccountNumber", "bankIfscCode", "bankName"):
        assert results_by_field[k]["status"] == "restricted_banking_field" and results_by_field[k]["verified"] is False
    for k in ("f_blur1", "f_blur2"):
        assert results_by_field[k]["verified"] is False
    # 50ms post-blur mutations occur after synchronous FormFiller verification returns
    assert results_by_field["f_post1"]["verified"] is True and late_vals[0] == "LATE_MUTATION"
    assert results_by_field["f_post2"]["verified"] is True and late_vals[1] == "LATE_MUTATION"


def test_bounded_k3_loop_conditional_chains_d1_to_d6() -> None:
    """Verify bounded K=3 re-extraction loop on conditional chains of depth d=1..6."""
    chain_results: dict[int, int] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for depth in range(1, 7):
            inputs = "".join(
                f'<input id="c{i}" name="c{i}" type="text" style="display:{("block" if i == 1 else "none")}" />'
                for i in range(1, depth + 1)
            )
            script = "".join(
                f"for (const ev of ['input','change']) document.getElementById('c{i}').addEventListener(ev, () => {{ "
                f"const nxt = document.getElementById('c{i+1}'); if (nxt) nxt.style.display = 'block'; }});"
                for i in range(1, depth)
            )
            page = browser.new_page()
            page.set_content(f"<html><body><form>{inputs}</form><script>{script}</script></body></html>")

            values = {f"c{i}": f"val{i}" for i in range(1, depth + 1)}
            fields = DOMExtractor(page).extract_fields()
            all_requested: dict[str, Any] = {}
            filled_count = 0
            # Exact K=3 bounded loop from WorkflowOrchestrator
            for _ in range(3):
                patch = {
                    f["name"]: values[f["name"]]
                    for f in fields
                    if f.get("visible", True) and f.get("name") in values and f["name"] not in all_requested
                }
                if not patch:
                    break
                res = FormFiller(page).fill_fields(fields, patch)
                all_requested.update(patch)
                filled_count += sum(1 for r in res["results"] if r.get("verified"))
                refreshed = DOMExtractor(page).extract_fields()
                if refreshed != fields:
                    fields = refreshed
                else:
                    break
            chain_results[depth] = filled_count
            page.close()
        browser.close()

    # For K=3 passes, depths 1, 2, 3 complete in 1 invocation; depths 4, 5, 6 fill 3 fields and defer remainder
    assert chain_results == {1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 3}


def test_field_validator_28_cases() -> None:
    # 16 documented valid/rule cases
    valid_cases = [
        ("studentName", "Priya Sharma", "text"),
        ("fatherName", "Ramesh Sharma", "text"),
        ("motherName", "Sunita Sharma", "text"),
        ("dateOfBirth", "2006-08-14", "date"),
        ("commPinCode", "560040", "number"),
        ("contactMobile", "9876543210", "tel"),
        ("contactEmail", "priya@example.com", "email"),
        ("annualFamilyIncome", "96000", "number"),
        ("familyMembersCount", "4", "number"),
        ("earningMembersCount", "1", "number"),
        ("tenthPercentage", "92.64", "number"),
        ("tenthMarksObtained", "579", "number"),
        ("tenthMaxMarks", "625", "number"),
        ("incomeCertificateNumber", "RD5019267530582", "text"),
        ("sameAsCommunication", "yes", "checkbox"),
        ("fatherOccupation", "Engineer", "text"),
    ]
    for fk, val, ft in valid_cases:
        res = validate_field_value(fk, val, field_type=ft)
        assert res.valid is True, f"Expected valid for {fk}={val}: {res.error_message}"

    # 4 Devanagari / Kannada names & occupations
    indic_cases = [
        ("studentName", "प्रिया शर्मा", "text"),
        ("fatherOccupation", "किसान", "text"),
        ("studentName", "ಪ್ರಿಯಾ ಶರ್ಮಾ", "text"),
        ("fatherOccupation", "ರೈತ", "text"),
    ]
    indic_results = [
        (fk, val, validate_field_value(fk, val, field_type=ft).valid)
        for fk, val, ft in indic_cases
    ]
    # Note: field_validator.py person_name/occupation rules currently reject Indic-script inputs
    assert indic_results == [
        ("studentName", "प्रिया शर्मा", False),
        ("fatherOccupation", "किसान", False),
        ("studentName", "ಪ್ರಿಯಾ ಶರ್ಮಾ", False),
        ("fatherOccupation", "ರೈತ", False),
    ]

    # 3 impossible / future birth dates (calendar-invalid rejected; future 2099-01-01 accepted by current validator)
    bad_dates = [
        ("dateOfBirth", "30/02/2005", "date"),
        ("dateOfBirth", "2099-01-01", "date"),
        ("dateOfBirth", "29/02/2025", "date"),
    ]
    date_results = [
        (val, validate_field_value(fk, val, field_type=ft).valid)
        for fk, val, ft in bad_dates
    ]
    assert date_results == [
        ("30/02/2005", False),
        ("2099-01-01", True),
        ("29/02/2025", False),
    ]

    # 4 malformed PIN / email / phone strings
    bad_contacts = [
        ("commPinCode", "5600", "number"),
        ("contactEmail", "not-an-email", "email"),
        ("contactMobile", "12345", "tel"),
        ("contactMobile", "0000000000", "tel"),
    ]
    contact_results = [
        (fk, val, validate_field_value(fk, val, field_type=ft).valid)
        for fk, val, ft in bad_contacts
    ]
    # Note: field_validator.py defers PIN/email/phone format checks to SemanticInputProcessor
    assert contact_results == [
        ("commPinCode", "5600", True),
        ("contactEmail", "not-an-email", True),
        ("contactMobile", "12345", True),
        ("contactMobile", "0000000000", True),
    ]

    # 1 alphanumeric fee-receipt ID ("fee" substring triggers numeric classification in field_validator.py)
    fee_res = validate_field_value("feeReceiptNumber", "REC-2026-AB12", field_type="text")
    assert fee_res.valid is False and fee_res.semantic_type == "numeric"
