"""
Turn regulatory PDFs into retrievable, typology-tagged chunks.

WHY NOT A 512-TOKEN SLIDING WINDOW
----------------------------------
The lazy way to chunk a PDF is to concatenate every page and cut every N tokens. It is also the
wrong way here, and provably so: a red-flag indicator is a self-contained unit of meaning — "a new
user funds a large initial deposit and withdraws the whole amount the next day" — and a blind window
will cut it in half, so the half that mentions "the next day" embeds far from the half that mentions
"large initial deposit", and neither retrieves cleanly. A chunk has to be a WHOLE indicator.

But the five documents do not share a structure, so there is no single split rule:

    FATF Virtual Assets Red Flags   bullet indicators grouped under a lead-in, under a section header
    FATF Recommendations            a numbered Recommendation is one coherent unit
    FinCEN SAR Narrative guidance   prose under question headers ("How did the activity occur?")
    FinCEN SAR FAQs                 question / answer
    FinCEN advisory FIN-2010-A001   prose with a "Potential Indicators of ..." section

So each source gets a PROFILE — the header patterns that begin a new unit in THAT document — and one
splitter walks the cleaned text, opens a new chunk at each header, keeps the section it is under as
metadata, and never breaks a bullet away from the line that introduces it. Chunks that overflow a
size cap are split at bullet or sentence boundaries, never mid-sentence.

WHY TAG A TYPOLOGY
------------------
The platform speaks in typologies — a case is a CYCLE, a SCATTER, a GATHER. The regulator speaks in
prose. `TYPOLOGY_KEYWORDS` is the bridge: it maps the regulator's language ("breaking down ... into
smaller sums") onto the platform's vocabulary (STRUCTURING), so an investigation of a SCATTER ring
can retrieve exactly the red flags a supervisor would expect to see cited, and not the other forty.

WHERE THE OUTPUT GOES
---------------------
`data/regulatory/chunks.jsonl` — under data/, which is gitignored. The chunks are derived from
copyrighted regulatory text; the pipeline that produces them is version-controlled, the text is not.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import re
from collections import Counter
from pathlib import Path

import fitz  # pymupdf

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "regulatory"
OUT_PATH = DATA_DIR / "chunks.jsonl"

TARGET_CHARS = 900      # a comfortable paragraph — one indicator group, not one indicator, not a page
MAX_CHARS = 1600        # above this, split at a bullet or sentence boundary
MIN_CHARS = 180         # below this, a chunk is a stray header; merge it forward


# --------------------------------------------------------------------------------------------------
# Cleaning. PDFs from FATF/FinCEN carry symbol-font bullets in the Private Use Area and a running
# header/footer stamped on every page. Both are noise that would otherwise embed into every chunk.
# --------------------------------------------------------------------------------------------------

# Symbol-font glyphs that render as bullets in the source. Map them to one marker BEFORE stripping
# the Private Use Area, or the PUA strip below would delete the bullet instead of keeping it.
_BULLET_GLYPHS = ["\uf0b7", "\uf0a7", "\uf0d8", "\uf06e", "\u2022", "\u25cf", "\u25aa", "\u2023"]
_PUA = re.compile("[\ue000-\uf8ff]")          # anything else in the Private Use Area is decoration


def clean_line(s: str) -> str:
    for g in _BULLET_GLYPHS:
        s = s.replace(g, "\u2022")
    s = _PUA.sub("", s)                          # drop remaining symbol-font decoration
    s = s.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\xa0", " ")
    return s.rstrip()


def _norm_running(ln: str) -> str:
    """Strip a leading or trailing bare page number so a header repeats identically across pages."""
    ln = re.sub(r"^\d{1,4}\s+", "", ln)
    ln = re.sub(r"\s+\d{1,4}$", "", ln)
    return ln.strip()


def _running_lines(pages: list[str], threshold: float = 0.4) -> set[str]:
    """
    Lines that appear on a large fraction of pages are the running header/footer, not content.

    "THE FATF RECOMMENDATIONS", "VIRTUAL ASSETS RED FLAG INDICATORS ..." — stamped on every page,
    meaningful once. The page number rides along and differs each page, so it is stripped before
    counting; a line seen on >40% of pages, short enough to be a header, is dropped everywhere.
    """
    counts: Counter[str] = Counter()
    for page in pages:
        for ln in {_norm_running(clean_line(raw)) for raw in page.split("\n")}:
            if ln:
                counts[ln] += 1
    cutoff = max(2, int(len(pages) * threshold))
    return {ln for ln, c in counts.items() if c >= cutoff and len(ln) < 120}


# --------------------------------------------------------------------------------------------------
# Per-source profiles: the header patterns that begin a new unit of meaning in each document.
# --------------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Profile:
    file: str
    source: str
    publisher: str
    year: int
    section_re: re.Pattern     # a top-level section header -> resets the section metadata
    unit_re: re.Pattern        # begins a new chunk within a section
    first_content_page: int    # 1-indexed; skip the cover, table of contents and acronym list


PROFILES: list[Profile] = [
    Profile(
        file="Virtual-Assets-Red-Flag-Indicators.pdf",
        source="FATF Virtual Assets Red Flag Indicators (2020)",
        publisher="FATF", year=2020, first_content_page=6,
        section_re=re.compile(r"^(Red Flag Indicators.*|Structural Red Flags.*)", re.I),
        unit_re=re.compile(r"^(Case Study\s+\d+|[A-Z][a-z].{0,70}(indicators?|users?|patterns?|profile)\s*)$"),
    ),
    Profile(
        file="fatf-recommendations-2012.pdf",
        source="FATF Recommendations (2012, updated)",
        publisher="FATF", year=2012, first_content_page=11,
        section_re=re.compile(r"^[A-Z]\.\s+[A-Z]"),        # "B. MONEY LAUNDERING AND CONFISCATION"
        unit_re=re.compile(r"^\d{1,2}\.\s*$"),             # a Recommendation number on its own line
    ),
    Profile(
        file="sarnarrcompletguidfinal_112003.pdf",
        source="FinCEN SAR Narrative Guidance (2003)",
        publisher="FinCEN", year=2003, first_content_page=2,
        section_re=re.compile(r"^(The Five Essential Elements|Guidance on Preparing).*", re.I),
        unit_re=re.compile(r"^(Who|What|When|Where|Why|How)\b.*\?\s*$|^Examples of\b"),
    ),
    Profile(
        file="SAR-FAQs-October-2025.pdf",
        source="FinCEN SAR FAQs (Oct 2025)",
        publisher="FinCEN", year=2025, first_content_page=1,
        section_re=re.compile(r"^(General Questions|Filing|Structuring).*", re.I),
        unit_re=re.compile(r"^(Question|Q)\b|^\d+\.\s+[A-Z].*\?\s*$"),
    ),
    Profile(
        file="fin-2010-a001.pdf",
        source="FinCEN Advisory FIN-2010-A001, Trade-Based Money Laundering",
        publisher="FinCEN", year=2010, first_content_page=1,
        section_re=re.compile(r"^(Potential Indicators|Background|Guidance to Financial).*", re.I),
        unit_re=re.compile(r"^•"),                    # each indicator bullet
    ),
]


# --------------------------------------------------------------------------------------------------
# Typology tagging: the regulator's prose -> the platform's vocabulary.
# --------------------------------------------------------------------------------------------------

TYPOLOGY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "STRUCTURING":  ("structur", "smaller sum", "just under", "reporting threshold", "ctr",
                     "evade the report", "evade currency", "evade any bsa", "below the report", "below the threshold"),
    "LAYERING":     ("layer", "complex series", "multiple account", "multiple bank", "multiple jurisdic",
                     "obfuscat", "conceal the source", "conceal the origin", "series of transaction"),
    "RAPID_MOVEMENT": ("same day", "day after", "immediately", "rapidly", "shortly after", "pass-through",
                       "pass through", "in and out", "withdraw the whole", "withdraws the whole"),
    "SCATTER":      ("separate account", "numerous account", "multiple transfer", "several beneficiar",
                     "many of the parties", "fan-out", "different accounts", "spread over multiple"),
    "GATHER":       ("single wallet", "one single", "consolidat", "funnel", "collected into", "fan-in"),
    "CYCLE":        ("circular", "round-trip", "returned to", "back to the originat", "loop"),
    "NEW_ACCOUNT":  ("new user", "new relationship", "newly opened", "initial deposit", "recently opened",
                     "inconsistent with the customer profile"),
    "SHELL_ENTITY": ("shell", "no legitimate business", "no business operations", "front compan",
                     "no evidence of legitimate"),
    "HIGH_RISK_GEO": ("foreign jurisdiction", "high-risk countr", "offshore", "darknet", "mixing", "tumbl",
                      "foreign vasp"),
}


_KW_PATTERNS = {t: [re.compile(r"\b" + re.escape(k)) for k in kws] for t, kws in TYPOLOGY_KEYWORDS.items()}


def tag_typologies(text: str) -> list[str]:
    """Match at word boundaries — otherwise 'ctr' fires inside 'electronic' and 'layer' inside 'player'."""
    low = text.lower()
    hits = [t for t, pats in _KW_PATTERNS.items() if any(p.search(low) for p in pats)]
    return hits or ["GENERAL"]


# --------------------------------------------------------------------------------------------------
# The splitter.
# --------------------------------------------------------------------------------------------------

def _join_lines(lines: list[str]) -> str:
    """
    Join a chunk's lines into one paragraph.

    A line ending in a hyphen is a COMPOUND term the PDF broke at a real hyphen ("conviction-\\nbased",
    "risk-\\nbased", "non-\\nprofit") — legal text is full of them — so the fragments are joined WITHOUT
    a space and the hyphen is kept. Every other line break is a wrap, joined with a space.
    """
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if out.endswith("-") and not out.endswith(" -"):
            out = out + ln                       # keep the compound hyphen: "conviction-" + "based"
        else:
            out = (out + " " + ln).strip() if out else ln
    return re.sub(r"\s{2,}", " ", out)


def _split_oversize(text: str) -> list[str]:
    """A chunk over the cap is split at bullet boundaries first, then sentences — never mid-sentence."""
    if len(text) <= MAX_CHARS:
        return [text]
    pieces, buf = [], ""
    # prefer bullet boundaries; fall back to sentence ends
    units = re.split(r"(?<=\.)\s+(?=•)|(?<=\.)\s+(?=[A-Z])", text)
    for u in units:
        if buf and len(buf) + len(u) > TARGET_CHARS:
            pieces.append(buf.strip())
            buf = u
        else:
            buf = (buf + " " + u).strip()
    if buf:
        pieces.append(buf.strip())
    return pieces


def chunk_document(path: Path, profile: Profile) -> list[dict]:
    doc = fitz.open(path)
    raw_pages = [doc[i].get_text() for i in range(doc.page_count)]
    running = _running_lines(raw_pages)

    chunks: list[dict] = []
    section = profile.source                      # until the first section header, attribute to the doc
    cur_lines: list[str] = []
    cur_page_start = profile.first_content_page   # a citation's page must be the page the text is on

    def flush(page_end: int) -> None:
        nonlocal cur_lines
        if not cur_lines:
            return
        body = _join_lines(cur_lines)
        cur_lines = []
        if len(body) < MIN_CHARS:                 # a stray header with no body — drop it
            return
        for piece in _split_oversize(body):
            if len(piece) < MIN_CHARS:
                continue
            chunks.append({
                "source": profile.source, "publisher": profile.publisher, "year": profile.year,
                "section": section, "page_start": cur_page_start, "page_end": page_end,
                "typologies": tag_typologies(piece), "text": piece,
            })

    for pno, page in enumerate(raw_pages, start=1):
        if pno < profile.first_content_page:
            continue                              # cover, table of contents, acronym list
        for raw in page.split("\n"):
            line = clean_line(raw)
            stripped = line.strip()
            if not stripped or stripped.isdigit() or _norm_running(stripped) in running:
                continue                          # blank, a bare page number, or the running header
            if re.search(r"\.{4,}", stripped):
                continue                          # a table-of-contents line with dot leaders
            if profile.section_re.match(stripped):
                flush(pno)
                section = stripped
                cur_page_start = pno
                continue
            if profile.unit_re.match(stripped) and cur_lines:
                flush(pno)
                cur_page_start = pno
            cur_lines.append(line)
    flush(len(raw_pages))
    doc.close()

    for i, c in enumerate(chunks):
        c["chunk_id"] = f"{profile.publisher.lower()}-{profile.year}-{i:03d}"
    return chunks


def build(out_path: Path = OUT_PATH) -> list[dict]:
    all_chunks: list[dict] = []
    for profile in PROFILES:
        path = DATA_DIR / profile.file
        if not path.exists():
            logger.warning("missing %s — skipping", profile.file)
            continue
        cs = chunk_document(path, profile)
        logger.info("%-55s %3d chunks", profile.file, len(cs))
        all_chunks.extend(cs)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        for c in all_chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    logger.info("wrote %d chunks -> %s", len(all_chunks), out_path)
    return all_chunks


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    ap.add_argument("--sample", action="store_true", help="print a few chunks per source and exit")
    args = ap.parse_args()

    chunks = build(args.out)

    if args.sample:
        by_source: dict[str, list[dict]] = {}
        for c in chunks:
            by_source.setdefault(c["source"], []).append(c)
        for source, cs in by_source.items():
            print("\n" + "=" * 90)
            print(f"{source}  —  {len(cs)} chunks")
            print("=" * 90)
            for c in cs[:2]:
                print(f"\n[{c['chunk_id']}] p{c['page_start']}-{c['page_end']} "
                      f"section={c['section'][:50]!r} typ={c['typologies']}")
                print(f"  {c['text'][:340]}...")


if __name__ == "__main__":
    main()
