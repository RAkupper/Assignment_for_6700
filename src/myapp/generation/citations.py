"""Check an answer against its sources in code (#57, cause 4). Pure, no model.

The prompt asks for a source number on every sentence. This checks what came
back: each sentence is backed by a number (its own, or the next one in its
paragraph), each number is a listed source, and every figure in the sentence
("20 hours", "60 days", "12 months") appears in the passage behind it. A small
model can cite [1] and still get the number wrong; this catches that case and the
page shows it.
"""

import re
from typing import Literal

from pydantic import BaseModel

from myapp.observability import CITATION_PROBLEMS
from myapp.vectordb.search import Hit

CITATION = re.compile(r"\[(\d+)\]")
# Split after ., ! or ? (and any citations that follow) before a capital letter.
BOUNDARY = re.compile(r"(?<=[.!?])((?:\s*\[\d+\])*)\s+(?=[A-Z(\"'])")
# An answer that opens with "[1]" puts each number before its sentence instead:
# "[1] First. [2] Second." Then split before the numbers, not after them.
LEADS_WITH_CITATION = re.compile(r"^\s*\[\d+\]")
BOUNDARY_BEFORE = re.compile(r"(?<=[.!?])\s+(?=(?:\[\d+\]\s*)+[A-Z(\"'])")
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
    sources: list[
        int
    ]  # the [n] numbers behind it: its own, or the next in its paragraph
    problem: Problem | None = None
    detail: str = ""  # e.g. "30 is not in source [1]"


class CitationCheck(BaseModel):
    """Every sentence of an answer, checked against the passages it cites."""

    sentences: int
    supported: int  # sentences with no problem
    checks: list[SentenceCheck]


def sentences(answer: str) -> list[str]:
    """Split an answer into sentences, each with its own citations.

    Citations usually end their sentence ("First [1]. Second [2]."), but a small
    model sometimes puts them first ("[1] First. [2] Second."); an answer that
    opens with a citation is read that way, so no number lands on the wrong
    sentence.
    """
    protected = answer
    for abbr in ABBREVIATIONS:
        protected = protected.replace(abbr, abbr.replace(".", "\x00"))
    if LEADS_WITH_CITATION.match(protected):
        parts = BOUNDARY_BEFORE.split(protected)
    else:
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


def _backing(paragraph: list[str], leading: bool) -> list[list[int]]:
    """The source numbers behind each sentence of one paragraph.

    A sentence's own numbers, or, when it has none, those of the nearest cited
    sentence after it in the paragraph ("A. B [1]." puts both on [1]); before it
    when the answer puts numbers first ("[1] A. B.").
    """
    own = [[int(n) for n in CITATION.findall(s)] for s in paragraph]
    backing: list[list[int]] = [[] for _ in own]
    carry: list[int] = []
    order = range(len(own)) if leading else range(len(own) - 1, -1, -1)
    for i in order:
        carry = own[i] or carry
        backing[i] = own[i] or carry
    return backing


ONLY_CITATIONS = re.compile(r"^\s*(?:\[\d+\]\s*)+$")
# A finished sentence ends in ., ! or ?, maybe with a closing quote or bracket and
# its citations: "... 20 hours." or "... 20 hours. [1]".
FINISHED = re.compile(r"[.!?][\"')\]]*(?:\s*\[\d+\])*\s*$")
SENTENCE_END = re.compile(r"[.!?][\"')]*(?:\s*\[\d+\])*(?=\s)")
WORD = re.compile(r"[a-z]{4,}")
COPIED = 0.8  # a sentence sharing this share of its words with a passage copies it
CLEARER = 0.3  # ...and shares this much more with it than with the passage it cites


def tidy_citations(answer: str, sources: list[Hit]) -> str:
    """Fix three ways a small model's answer misplaces or loses its citations.

    Before the check, so the page and the check both see the fixed answer:

    - A paragraph that is only numbers ("[1]") joins the paragraph it belongs to,
      so the sentences it cites are not flagged as having no source.
    - A last sentence cut off by the token limit ("... allowed a 15-day") is
      dropped, as long as a finished sentence comes before it.
    - A sentence that cites one passage but copies another, or states a figure
      only another passage has, cites that passage instead.
    """
    answer = _attach_lone_citations(answer)
    answer = _drop_unfinished(answer)
    return _renumber(answer, sources)


def _attach_lone_citations(answer: str) -> str:
    """Join lines that hold only citations to the paragraph they belong to.

    When numbers end their sentences that is the paragraph before; when the answer
    puts numbers first, the one after.
    """
    lines = answer.split("\n")
    if not any(ONLY_CITATIONS.match(line) for line in lines):
        return answer
    leading = bool(LEADS_WITH_CITATION.match(answer))
    if leading:
        lines.reverse()
    out: list[str] = []
    for line in lines:
        filled = [i for i, kept in enumerate(out) if kept.strip()]
        if ONLY_CITATIONS.match(line) and filled:
            last = filled[-1]
            numbers = line.strip()
            out[last] = (
                f"{numbers} {out[last].lstrip()}"
                if leading
                else f"{out[last].rstrip()} {numbers}"
            )
            del out[last + 1 :]
        else:
            out.append(line)
    if leading:
        out.reverse()
    return "\n".join(out)


def _drop_unfinished(answer: str) -> str:
    """Cut a last sentence that stops mid-way, keeping the finished ones."""
    text = answer.rstrip()
    if not text or FINISHED.search(text):
        return answer
    protected = text
    for abbr in ABBREVIATIONS:
        protected = protected.replace(abbr, abbr.replace(".", "\x00"))
    ends = [m.end() for m in SENTENCE_END.finditer(protected)]
    return text[: ends[-1]] if ends else answer


def _words(text: str) -> set[str]:
    """The longer words of a text, lower-cased, without its citations."""
    return set(WORD.findall(CITATION.sub(" ", text).lower()))


def _renumber(answer: str, sources: list[Hit]) -> str:
    """Point each singly cited sentence at the passage it actually uses."""
    passages = [_passage(h) for h in sources]
    figures = [_figures(p) for p in passages]
    words = [_words(p) for p in passages]
    paragraphs = []
    for block in answer.split("\n"):
        parts = sentences(block)
        fixed = [_better_source(s, figures, words) for s in parts]
        paragraphs.append(" ".join(fixed) if fixed != parts else block)
    return "\n".join(paragraphs)


def _better_source(
    sentence: str, figures: list[set[str]], words: list[set[str]]
) -> str:
    """The sentence citing the passage it copies or takes its figures from.

    Only a sentence with one number of its own is changed, and only to a passage
    that has every figure the sentence states.
    """
    own = set(CITATION.findall(sentence))
    if len(own) != 1:
        return sentence
    cited = int(own.pop())
    if not 1 <= cited <= len(figures):
        return sentence
    stated, said = _figures(sentence), _words(sentence)

    def overlap(n: int) -> float:
        """Share of the sentence's words that passage ``n`` also has."""
        return len(said & words[n - 1]) / len(said) if said else 0.0

    candidates = [
        n for n in range(1, len(figures) + 1) if n != cited and stated <= figures[n - 1]
    ]
    if not candidates:
        return sentence
    best = max(candidates, key=overlap)
    wrong_figures = not stated <= figures[cited - 1]
    copies_other = overlap(best) >= COPIED and overlap(best) - overlap(cited) >= CLEARER
    if not (wrong_figures or copies_other):
        return sentence
    CITATION_PROBLEMS.labels("renumbered").inc()
    return sentence.replace(f"[{cited}]", f"[{best}]")


def check_citations(answer: str, sources: list[Hit]) -> CitationCheck:
    """Check each sentence's citations and figures against the sources behind it.

    A sentence without a number of its own is backed by the next number in its
    paragraph, and its figures are checked against that source; it is flagged
    ``no_source`` only when no number backs it.
    """
    supported = [_figures(_passage(h)) for h in sources]
    leading = bool(LEADS_WITH_CITATION.match(answer))
    checks = []
    for block in answer.split("\n"):
        paragraph = sentences(block)
        for sentence, cited in zip(
            paragraph, _backing(paragraph, leading), strict=True
        ):
            checks.append(_check(sentence, cited, supported))
    good = sum(c.problem is None for c in checks)
    return CitationCheck(sentences=len(checks), supported=good, checks=checks)


def _check(sentence: str, cited: list[int], supported: list[set[str]]) -> SentenceCheck:
    """One sentence checked against the sources numbered ``cited``."""
    check = SentenceCheck(text=sentence, sources=cited)
    unknown = [n for n in cited if not 1 <= n <= len(supported)]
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
    return check
