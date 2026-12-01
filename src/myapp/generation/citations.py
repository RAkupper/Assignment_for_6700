"""Check an answer against its sources in code (#57, cause 4). Pure, no model.

The prompt asks for a source number on every sentence. This checks what came
back: each sentence has a number, each number is a listed source, and every
figure in the sentence ("20 hours", "60 days", "12 months") appears in a cited
passage. A small model can cite [1] and still get the number wrong; this
catches that case and the page shows it.
"""

import re
from typing import Literal

from pydantic import BaseModel

from myapp.observability import CITATION_PROBLEMS
from myapp.vectordb.search import Hit

CITATION = re.compile(r"\[(\d+)\]")
# Split after ., ! or ? (and any citations that follow) before a capital letter.
BOUNDARY = re.compile(r"(?<=[.!?])((?:\s*\[\d+\])*)\s+(?=[A-Z(\"'])")
ABBREVIATIONS = ("U.S.", "e.g.", "i.e.", "etc.", "No.", "Sec.")
LEGAL_CITE = re.compile(r"\b\d+\s+CFR\s+[\d.]+[a-z]?(?:\([0-9a-zA-Z]+\))*")
# Not "F-1", "I-20" or the "(9)" of a paragraph: those are names, not figures.
FIGURE = re.compile(r"(?<![\w.(-])\d+(?:,\d{3})*(?:\.\d+)?(?![\w)])")
# "Ask your DSO" is advice, not a claim about the rules, so it needs no source.
# "The DSO may authorize..." is a claim and does.
REFERRAL = re.compile(
    r"\b(ask|confirm|check|contact|consult|talk|speak|verify)\b[^.]*"
    r"\b(DSO|Designated School Official|Responsible Officer|attorney|lawyer)\b",
    re.I,
)
WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
    "twenty": 20, "thirty": 30, "sixty": 60, "ninety": 90, "hundred": 100,
}  # fmt: skip
NUMBER_WORD = re.compile(rf"\b({'|'.join(WORDS)})\b", re.I)

Problem = Literal["no_source", "unknown_source", "number_not_in_source"]


class SentenceCheck(BaseModel):
    """One sentence of the answer and what was wrong with it, if anything."""

    text: str
    sources: list[int]  # the [n] numbers it cites
    problem: Problem | None = None
    detail: str = ""  # e.g. "30 is not in source [1]"


class CitationCheck(BaseModel):
    """Every sentence of an answer, checked against the passages it cites."""

    sentences: int
    supported: int  # sentences with no problem
    checks: list[SentenceCheck]


def sentences(answer: str) -> list[str]:
    """Split an answer into sentences, keeping each one's trailing citations."""
    protected = answer
    for abbr in ABBREVIATIONS:
        protected = protected.replace(abbr, abbr.replace(".", "\x00"))
    parts = BOUNDARY.sub(lambda m: f"{m.group(1)}\x01", protected).split("\x01")
    return [p.replace("\x00", ".").strip() for p in parts if p.strip()]


def _figures(text: str) -> set[str]:
    """Numbers stated in a text, with number words as digits, citations removed."""
    plain = NUMBER_WORD.sub(lambda m: str(WORDS[m.group(1).lower()]), text)
    plain = LEGAL_CITE.sub(" ", CITATION.sub(" ", plain))
    return {f.replace(",", "") for f in FIGURE.findall(plain)}


def _passage(hit: Hit) -> str:
    """Everything a cited source says: heading, lead-in, text, subparagraphs, dates."""
    parts = [hit.heading_path, hit.parent_text, hit.text]
    parts += [c.text for c in hit.children]
    parts += [d[:10] for d in (hit.valid_from, hit.valid_to) if d]
    return " ".join(parts)


def check_citations(answer: str, sources: list[Hit]) -> CitationCheck:
    """Check each sentence's citations and figures against the sources it names."""
    supported = [_figures(_passage(h)) for h in sources]
    checks = []
    for sentence in sentences(answer):
        cited = [int(n) for n in CITATION.findall(sentence)]
        check = SentenceCheck(text=sentence, sources=cited)
        unknown = [n for n in cited if not 1 <= n <= len(sources)]
        if not cited:
            if not REFERRAL.search(sentence) or _figures(sentence):
                check.problem = "no_source"
        elif unknown:
            check.problem = "unknown_source"
            check.detail = f"there is no source [{unknown[0]}]"
        else:
            backed = set().union(*(supported[n - 1] for n in cited))
            missing = sorted(_figures(sentence) - backed, key=float)
            if missing:
                check.problem = "number_not_in_source"
                names = " or ".join(f"[{n}]" for n in dict.fromkeys(cited))
                check.detail = f"{missing[0]} is not in source {names}"
        if check.problem:
            CITATION_PROBLEMS.labels(check.problem).inc()
        checks.append(check)
    good = sum(c.problem is None for c in checks)
    return CitationCheck(sentences=len(checks), supported=good, checks=checks)
