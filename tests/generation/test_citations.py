"""The code's check of each answer sentence against the sources it cites."""

import pytest

from myapp.generation.citations import check_citations, sentences, tidy_citations
from myapp.vectordb.search import Hit, SubParagraph


def hit(text: str, children: list[str] | None = None) -> Hit:
    return Hit(
        provision_id="8 CFR 214.2(f)(9)(i)",
        score=1.0,
        relevance=1.0,
        heading_path="(9) Employment > (i) On-campus employment",
        parent_text="",
        text=text,
        source="ecfr",
        authority="regulation",
        status="in_force",
        visa_types=["F-1"],
        valid_from="2024-01-01T00:00:00Z",
        valid_to=None,
        children=[
            SubParagraph(provision_id=f"c{i}", label=f"({i})", text=t)
            for i, t in enumerate(children or [])
        ],
    )


CAMPUS = hit(
    "Employment may not exceed twenty hours a week while school is in session."
)


def test_sentences_keep_their_citations_and_abbreviations() -> None:
    answer = "Yes, in the U.S. you may [1]. Ask first. [2] Then wait [1][2]."
    assert sentences(answer) == [
        "Yes, in the U.S. you may [1].",
        "Ask first. [2]",
        "Then wait [1][2].",
    ]


def test_a_number_backs_the_sentences_before_it_in_its_paragraph() -> None:
    answer = "You may work 20 hours a week. Breaks differ [1].\nYou may work 30 hours."
    checks = check_citations(answer, [CAMPUS]).checks
    assert [c.sources for c in checks] == [[1], [1], []]  # not across the line break
    assert [c.problem for c in checks] == [None, None, "no_source"]
    wrong = check_citations("You may work 30 hours a week. Ask first [1].", [CAMPUS])
    assert wrong.checks[0].problem == "number_not_in_source"  # backed, still checked


def test_citations_before_their_sentences_stay_with_them() -> None:
    answer = "[1] You may work 20 hours a week. [2] Breaks are different. [1] Ask."
    assert sentences(answer) == [
        "[1] You may work 20 hours a week.",
        "[2] Breaks are different.",
        "[1] Ask.",
    ]
    checks = check_citations(answer, [CAMPUS]).checks
    assert [c.problem for c in checks] == [None, "unknown_source", None]
    assert checks[1].detail == "there is no source [2]"


def test_a_number_written_out_in_the_source_counts() -> None:
    check = check_citations("You may work 20 hours a week [1].", [CAMPUS])
    assert (check.sentences, check.supported) == (1, 1)


def test_a_number_the_cited_source_does_not_have_is_flagged() -> None:
    check = check_citations("You may work 30 hours a week [1].", [CAMPUS])
    assert check.checks[0].problem == "number_not_in_source"
    assert check.checks[0].detail == "30 is not in source [1]"


def test_subparagraphs_and_dates_back_a_sentence_too() -> None:
    source = hit("The student may work as follows:", ["Up to 12 months in total."])
    check = check_citations(
        "It allows 12 months [1]. In force since 2024 [1].", [source]
    )
    assert check.supported == 2


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("You may work on campus.", "no_source"),
        ("You may work on campus [3].", "unknown_source"),
        ("Ask your DSO before you travel.", None),  # a referral, not a claim
        ("Confirm this with an immigration attorney.", None),
        ("The DSO may authorize a reduced course load.", "no_source"),  # a claim
        ("An F-1 student needs Form I-20 [1].", None),  # names, not figures
        ("See 8 CFR 214.2(f)(9)(i) [1].", None),
    ],
)
def test_what_counts_as_a_problem(answer: str, problem: str | None) -> None:
    assert check_citations(answer, [CAMPUS]).checks[0].problem == problem


ADMISSION = hit(
    "An F nonimmigrant may be admitted for up to 4 years, plus 30 day periods for "
    "arrival and departure."
)
DEPARTURE = hit(
    "An F-1 student who has completed a course of study will be allowed an additional "
    "30-day period to prepare for departure from the United States. An F-1 student "
    "authorized to withdraw from classes will be allowed a 15-day period for departure."
)


def test_a_paragraph_of_only_numbers_joins_the_one_it_cites() -> None:
    answer = "You may work twenty hours. Breaks are different.\n\n[1]"
    tidy = tidy_citations(answer, [CAMPUS])
    assert tidy == "You may work twenty hours. Breaks are different. [1]"
    assert check_citations(tidy, [CAMPUS]).supported == 2
    # Numbers first: the lone number belongs to the paragraph after it.
    assert tidy_citations("[1]\nYou may work 20 hours.", [CAMPUS]) == (
        "[1] You may work 20 hours."
    )


def test_a_last_sentence_cut_off_by_the_token_limit_is_dropped() -> None:
    cut = "You may work 20 hours a week [1]. A student who withdraws gets a 15-day"
    assert tidy_citations(cut, [CAMPUS]) == "You may work 20 hours a week [1]."
    leading = "[1] You may work 20 hours a week. In the U.S. a student who withdraws"
    assert tidy_citations(leading, [CAMPUS]) == "[1] You may work 20 hours a week."
    for kept in [
        "You may work 20 hours a week [1].",
        "[1] You may work 20 hours",
        "Ask your DSO. [1]",
    ]:  # finished, or nothing finished to keep
        assert tidy_citations(kept, [CAMPUS]) == kept


def test_a_sentence_copying_another_passage_cites_that_passage() -> None:
    copied = (
        "[1] An F-1 student who has completed a course of study will be allowed an "
        "additional 30-day period to prepare for departure from the United States."
    )
    tidy = tidy_citations(copied, [ADMISSION, DEPARTURE])
    assert tidy.startswith("[2] An F-1 student")
    assert check_citations(tidy, [ADMISSION, DEPARTURE]).checks[0].sources == [2]


def test_a_figure_only_another_passage_has_moves_the_citation() -> None:
    answer = "A student who withdraws gets 15 days [1]."
    assert tidy_citations(answer, [ADMISSION, DEPARTURE]) == (
        "A student who withdraws gets 15 days [2]."
    )


def test_a_right_or_unclear_citation_is_left_alone() -> None:
    sources = [CAMPUS, DEPARTURE]
    for answer in [
        "You may work 20 hours a week while school is in session [1].",
        "You may work 20 hours a week [1][2].",  # two numbers: not guessed
        "You may work 25 hours a week [1].",  # no passage has 25
        "You may work 20 hours a week [3].",  # no such source; the check flags it
    ]:
        assert tidy_citations(answer, sources) == answer
