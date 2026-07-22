"""
The regulatory RAG tier: chunking, typology tagging, retrieval, and the citation guardrail.

None of these touch Postgres or the embedding server. What is pinned is the behaviour that makes the
tier trustworthy: the chunker turns messy PDF text into clean units, the typology map does not fire
on coincidental substrings, retrieval degrades to nothing when its backends are gone, and a write-up
cannot cite an authority it was never shown.
"""
import pytest

from pipelines.rag import chunk_regulatory as ch
from services.case_manager.src import guardrails, regulatory


# ---- cleaning -------------------------------------------------------------------------------------

def test_clean_line_maps_the_bullet_glyph_and_strips_the_rest_of_the_private_use_area():
    #  is a symbol-font bullet (keep, as "•");  is decoration (drop).
    assert ch.clean_line(" a red flag  7") == "• a red flag  7"


def test_clean_line_normalises_smart_quotes_and_dashes():
    assert ch.clean_line("the “client’s” funds — moved") == 'the "client\'s" funds - moved'


def test_norm_running_strips_a_leading_or_trailing_page_number():
    assert ch._norm_running("7 THE FATF RECOMMENDATIONS") == "THE FATF RECOMMENDATIONS"
    assert ch._norm_running("VIRTUAL ASSETS RED FLAG INDICATORS 12") == "VIRTUAL ASSETS RED FLAG INDICATORS"


def test_running_header_is_detected_even_when_the_page_number_rides_along():
    # The same header on every page, each with a different page number, must still be caught.
    pages = [f"REPORT TITLE {n}\nsome unique body line {n}" for n in range(10)]
    running = ch._running_lines(pages)
    assert "REPORT TITLE" in running
    assert "some unique body line 3" not in running       # unique content is not a header


def test_join_lines_keeps_a_compound_hyphen_but_spaces_a_wrapped_line():
    # "conviction-" + "based" is a real legal compound; a normal wrap gets a space.
    assert ch._join_lines(["conviction-", "based confiscation"]) == "conviction-based confiscation"
    assert ch._join_lines(["the funds", "were moved"]) == "the funds were moved"


# ---- typology tagging -----------------------------------------------------------------------------

def test_a_structuring_passage_is_tagged_structuring():
    text = "breaking a sum into smaller sums just under the reporting threshold to evade currency reporting"
    assert "STRUCTURING" in ch.tag_typologies(text)


def test_typology_keywords_match_at_word_boundaries_not_inside_other_words():
    # 'ctr' lives inside 'electronic'; 'layer' inside 'player'. Neither should fire.
    tags = ch.tag_typologies("an electronic payment from a football player")
    assert "STRUCTURING" not in tags
    assert "LAYERING" not in tags


def test_text_with_no_typology_signal_is_general():
    assert ch.tag_typologies("countries should maintain adequate records") == ["GENERAL"]


def test_oversize_text_splits_and_small_text_does_not():
    assert ch._split_oversize("short.") == ["short."]
    long = " ".join(f"Sentence number {i} about a transfer." for i in range(200))
    pieces = ch._split_oversize(long)
    assert len(pieces) > 1
    assert all(len(p) <= ch.MAX_CHARS for p in pieces)


# ---- retrieval: the typology filter and graceful degradation --------------------------------------

RING_PACK = {"case_id": "x", "decision": "REVIEW",
             "rules": [{"typology": "SCATTER"}], "ring": {"hops": 12}}


def test_case_typologies_adds_cycle_for_a_ring_and_carries_the_rules():
    typ = regulatory.case_typologies(RING_PACK)
    assert "CYCLE" in typ and "SCATTER" in typ


def test_a_case_with_no_typology_has_nothing_to_cite():
    plain = {"case_id": "y", "decision": "REVIEW", "rules": [], "ring": None}
    assert regulatory.case_typologies(plain) == []


def test_retrieval_returns_nothing_and_never_embeds_when_there_is_no_typology(monkeypatch):
    # No typology -> no query at all. If _embed were called it would explode; it must not be.
    monkeypatch.setattr(regulatory, "_embed",
                        lambda t: (_ for _ in ()).throw(AssertionError("must not embed")))
    plain = {"case_id": "y", "decision": "REVIEW", "rules": [], "ring": None}
    assert regulatory.relevant_indicators(plain) == []


def test_retrieval_returns_nothing_when_the_embedding_server_is_down(monkeypatch):
    monkeypatch.setattr(regulatory, "_embed", lambda t: (_ for _ in ()).throw(ConnectionError()))
    assert regulatory.relevant_indicators(RING_PACK) == []


def test_citation_corpus_returns_empty_when_the_store_is_down(monkeypatch):
    monkeypatch.setattr(regulatory, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no db")))
    assert regulatory.citation_corpus() == set()


# ---- guardrail 5: citation grounding --------------------------------------------------------------

ALLOWED = {"FATF Virtual Assets Red Flag Indicators (2020)",
           "FinCEN SAR Narrative Guidance (2003)"}


def test_a_citation_the_model_was_given_passes_even_with_a_looser_string():
    answer = {"citations": ["FATF Virtual Assets Red Flag Indicators"]}   # no "(2020)"
    assert guardrails.assert_citations_grounded(answer, ALLOWED) == []


def test_an_invented_citation_is_caught():
    answer = {"citations": ["FATF Recommendation 20"]}                    # never retrieved
    assert guardrails.assert_citations_grounded(answer, ALLOWED) == ["FATF Recommendation 20"]


def test_a_fabricated_advisory_code_in_the_prose_is_caught():
    answer = {"narrative": "This matches advisory FIN-2099-A001 on novel typologies.", "citations": []}
    assert "FIN-2099-A001" in guardrails.assert_citations_grounded(answer, ALLOWED)


def test_no_citations_is_clean():
    assert guardrails.assert_citations_grounded({"narrative": "no ring found"}, ALLOWED) == []


# ---- end-to-end chunking, only if the real PDFs are present ---------------------------------------

_PDF = ch.DATA_DIR / "Virtual-Assets-Red-Flag-Indicators.pdf"


@pytest.mark.skipif(not _PDF.exists(), reason="regulatory PDFs are gitignored; present only locally")
def test_chunking_the_va_report_yields_clean_typed_indicators():
    profile = next(p for p in ch.PROFILES if p.file == _PDF.name)
    chunks = ch.chunk_document(_PDF, profile)

    assert len(chunks) > 20
    # front matter and running headers are gone
    assert not any("©FATF/OECD" in c["text"] for c in chunks)
    assert not any(c["text"].count(".") > 20 and "...." in c["text"] for c in chunks)
    # at least some carry a real transaction typology, and every chunk has a page and a source
    assert any(c["typologies"] != ["GENERAL"] for c in chunks)
    assert all(c["page_start"] >= profile.first_content_page for c in chunks)
    assert all(c["source"] and c["chunk_id"] for c in chunks)
