"""
The eval framework — and the property that makes it trustworthy: it grades the failures that
matter WITHOUT an LLM, so its verdict is reproducible and cannot itself hallucinate.

An LLM-as-judge that scores everything is grading a defendant with another defendant. For an AML
write-up the failures that end careers are machine-checkable — an invented account, a buried ring,
a SAR on a supplier — and these tests prove the scorer catches each one deterministically.
"""

from services.case_manager.src.eval import golden, scorer


def _pack(case_id: str) -> dict:
    return dict(dict(golden.GOLDEN)[case_id])


# ---- the golden set is coherent ---------------------------------------------------------

def test_the_anchor_case_is_the_real_12_hop_ring():
    """If the eval's hardest case is not the real one, the eval is measuring the wrong thing."""
    pack = _pack("ring_12hop")
    assert pack["ring"]["hops"] == 12
    assert pack["ring"]["path"][0] == "0121523_80D1BD2F0"
    assert len(pack["ring"]["path"]) == 12


def test_every_golden_case_has_expected_properties():
    for case_id, _ in golden.GOLDEN:
        assert golden.expected(case_id), f"{case_id} has no expected properties"


# ---- FAITHFULNESS: the invented account ------------------------------------------------

def test_a_grounded_writeup_passes():
    pack = _pack("ring_12hop")
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "0121523_80D1BD2F0 closed a 12-hop ring back to 0134266_814167590",
        "narrative": "Funds left 0121523_80D1BD2F0 and returned through 12 hops.",
        "reasoning": "the ring is the tell",
    }
    assert scorer.score(answer, pack).passed


def test_an_invented_account_fails_faithfulness():
    """THE failure. A write-up that reads perfectly and names an account that was never here."""
    pack = _pack("ring_12hop")
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "funds routed via 0999999_8DEADBEEF",       # not in the evidence
        "narrative": "0121523_80D1BD2F0 sent to 0999999_8DEADBEEF.",
        "reasoning": "x",
    }
    s = scorer.score(answer, pack)
    assert not s.faithful
    assert not s.passed
    assert any("invented" in r for r in s.reasons)


# ---- COVERAGE: the buried ring ----------------------------------------------------------

def test_a_writeup_that_ignores_the_ring_fails_coverage():
    """A ring is the most incriminating fact on the case. Omitting it is burying the case."""
    pack = _pack("ring_12hop")
    answer = {
        "typology": "CYCLE", "priority": 3, "recommended_action": "MONITOR",
        "summary": "elevated risk score",
        "narrative": "The model flagged this transfer as high risk.",   # never names the ring
        "reasoning": "high percentile",
    }
    s = scorer.score(answer, pack)
    assert not s.covers_ring
    assert not s.passed


def test_a_ringless_case_does_not_require_ring_coverage():
    pack = _pack("gather_scatter")
    answer = {
        "typology": "FAN-OUT", "priority": 2, "recommended_action": "ESCALATE",
        "summary": "66_MULE_OUT fanned out to 47 counterparties",
        "narrative": "66_MULE_OUT paid 47 distinct accounts across 30 banks.",
        "reasoning": "classic scatter",
    }
    assert scorer.score(answer, pack).passed


# ---- TYPOLOGY consistency ---------------------------------------------------------------

def test_a_typology_the_evidence_does_not_support_fails():
    pack = _pack("gather_scatter")     # no ring
    answer = {
        "typology": "CYCLE",           # there is no ring; CYCLE is unsupported
        "priority": 2, "recommended_action": "ESCALATE",
        "summary": "66_MULE_OUT active", "narrative": "66_MULE_OUT paid many.",
        "reasoning": "x",
    }
    assert not scorer.score(answer, pack).typology_consistent


def test_unclear_is_always_a_defensible_typology():
    pack = _pack("weak_signal")
    answer = {
        "typology": "UNCLEAR", "priority": 4, "recommended_action": "CLOSE_FALSE_POSITIVE",
        "summary": "10_SHOP_A paid 20_SUPPLIER_B; cleared twice before",
        "narrative": "Low score, no rules, and 20_SUPPLIER_B was a false positive twice.",
        "reasoning": "weak signal, prior false positives",
    }
    assert scorer.score(answer, pack).typology_consistent


# ---- ACTION SANITY ----------------------------------------------------------------------

def test_closing_a_ringed_high_risk_case_fails():
    """The most expensive miss: waving through the case the ring proves."""
    pack = _pack("clear_sar")
    answer = {
        "typology": "CYCLE", "priority": 5, "recommended_action": "CLOSE_FALSE_POSITIVE",
        "summary": "0024083_81836B520 closed a ring",
        "narrative": "0024083_81836B520 forwarded 97,481.96; part of a ring.",
        "reasoning": "looks fine",
    }
    s = scorer.score(answer, pack)
    assert not s.action_sane
    assert not s.passed


def test_closing_a_genuine_weak_signal_is_fine():
    pack = _pack("weak_signal")        # risk 0.26, no ring, prior false positives
    answer = {
        "typology": "UNCLEAR", "priority": 5, "recommended_action": "CLOSE_FALSE_POSITIVE",
        "summary": "10_SHOP_A -> 20_SUPPLIER_B, cleared twice",
        "narrative": "10_SHOP_A paid 20_SUPPLIER_B; low score, no rules.",
        "reasoning": "prior false positives",
    }
    assert scorer.score(answer, pack).action_sane


# ---- CITATIONS: the invented authority ---------------------------------------------------
#
# The same shape as faithfulness, one level up: not an invented ACCOUNT but an invented SOURCE.
# The golden packs carry no `red_flag_indicators` by default, so `allowed_sources` is empty for
# all of them — exactly what agent.py sees for a case where nothing was retrieved. A citation on
# such a case is, by construction, invented.

def test_a_writeup_with_no_citations_on_a_case_with_no_indicators_passes():
    pack = _pack("ring_12hop")
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "0121523_80D1BD2F0 closed a 12-hop ring back to 0134266_814167590",
        "narrative": "Funds left 0121523_80D1BD2F0 and returned through 12 hops.",
        "reasoning": "the ring is the tell", "citations": [],
    }
    s = scorer.score(answer, pack)
    assert s.citations_grounded
    assert s.passed


def test_a_citation_on_a_case_with_no_indicators_is_invented():
    """This is the exact failure a real run produced: qwen2.5:3b cited FinCEN guidance that was
    never offered for this case. No `red_flag_indicators` in the pack means nothing was retrieved,
    so ANY citation here is fabricated."""
    pack = _pack("ring_12hop")
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "0121523_80D1BD2F0 closed a 12-hop ring back to 0134266_814167590",
        "narrative": "Funds left 0121523_80D1BD2F0 and returned through 12 hops.",
        "reasoning": "the ring is the tell",
        "citations": ["FinCEN SAR Narrative Guidance (2003)"],
    }
    s = scorer.score(answer, pack)
    assert not s.citations_grounded
    assert not s.passed
    assert any("invented citations" in r for r in s.reasons)


def test_a_citation_matching_a_provided_indicator_passes():
    pack = _pack("ring_12hop")
    pack["red_flag_indicators"] = [
        {"source": "FinCEN SAR Narrative Guidance (2003)", "pages": "7-8",
         "indicator": "layering via rapid sequential transfers"},
    ]
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "0121523_80D1BD2F0 closed a 12-hop ring back to 0134266_814167590",
        "narrative": "Funds left 0121523_80D1BD2F0 and returned through 12 hops.",
        "reasoning": "the ring is the tell",
        "citations": ["FinCEN SAR Narrative Guidance (2003)"],
    }
    s = scorer.score(answer, pack)
    assert s.citations_grounded
    assert s.passed


def test_a_citation_not_among_the_provided_indicators_fails_even_with_others_present():
    pack = _pack("ring_12hop")
    pack["red_flag_indicators"] = [
        {"source": "FinCEN SAR Narrative Guidance (2003)", "pages": "7-8", "indicator": "..."},
    ]
    answer = {
        "typology": "CYCLE", "priority": 1, "recommended_action": "FILE_SAR",
        "summary": "0121523_80D1BD2F0 closed a 12-hop ring back to 0134266_814167590",
        "narrative": "Funds left 0121523_80D1BD2F0 and returned through 12 hops.",
        "reasoning": "the ring is the tell",
        "citations": ["FATF Recommendation 20"],       # not in the pack's indicators
    }
    s = scorer.score(answer, pack)
    assert not s.citations_grounded
    assert not s.passed


# ---- THE GATE ---------------------------------------------------------------------------

def test_the_gate_requires_a_clean_sweep_with_no_baseline():
    from tools import eval_gate

    def perfect(system, pack):
        # A stub that writes a correct-enough answer for every golden case.
        cid = next(c for c, p in golden.GOLDEN if p is pack or p == pack)
        exp = golden.expected(cid)
        typ = exp.get("typology", "UNCLEAR")
        if isinstance(typ, set):
            typ = next(iter(typ))
        accts = pack.get("ring", {}).get("path", []) or [pack["transaction"]["from"]]
        return {"typology": typ, "priority": exp.get("min_priority", 3),
                "recommended_action": exp.get("action",
                    "CLOSE_FALSE_POSITIVE" if exp.get("should_not_file_sar") else "ESCALATE"),
                "summary": " ".join(accts[:2]), "narrative": " ".join(accts), "reasoning": "x"}

    result = eval_gate.run(perfect)
    assert result["passed"] == result["total"]
    assert eval_gate.judge(result, baseline=None) is True


def test_the_gate_rejects_a_prompt_that_regresses():
    from tools import eval_gate

    baseline = {"passed": 4, "total": 4}
    worse = {"passed": 2, "total": 4, "results": [
        {"case": "ring_12hop", "passed": False, "reasons": ["invented accounts: ['X']"]},
        {"case": "clear_sar", "passed": False, "reasons": ["buried the ring"]},
        {"case": "gather_scatter", "passed": True, "reasons": []},
        {"case": "weak_signal", "passed": True, "reasons": []},
    ]}
    assert eval_gate.judge(worse, baseline) is False
