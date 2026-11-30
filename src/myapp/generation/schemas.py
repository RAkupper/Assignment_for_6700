"""API request and answer shapes for retrieval-grounded generation."""

from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from myapp.generation.citations import CitationCheck
from myapp.ingest.schema import SourceName, VisaType
from myapp.vectordb.search import Hit


class QuestionRequest(BaseModel):
    """A question to /ask or /retrieve, with optional filters."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    k: int | None = Field(default=None, ge=1, le=10)
    as_of: date | None = None
    visa_type: VisaType | None = None
    sources: list[SourceName] | None = None
    include_proposed: bool = False

    @field_validator("question")
    @classmethod
    def has_a_word(cls, value: str) -> str:
        """Refuse input with no letters, such as "?", before it costs a search."""
        if not any(c.isalpha() for c in value):
            raise ValueError("the question needs at least one word")
        return value

    @field_validator("as_of")
    @classmethod
    def not_in_the_future(cls, value: date | None) -> date | None:
        """Refuse dates after tomorrow: no rules exist yet (a day covers time zones)."""
        if value is not None and value > datetime.now(UTC).date() + timedelta(days=1):
            raise ValueError(
                "the date can't be in the future; leave it blank for today's rules"
            )
        return value


class Answer(BaseModel):
    """An answer with the passages it cites; citation [1] is sources[0]."""

    answer: str
    # Citation [1] corresponds to sources[0]; text is the full passage, while the
    # prompt may get a shorter excerpt of it.
    sources: list[Hit]
    status: Literal["answered", "insufficient_evidence", "model_unavailable"] = (
        "answered"  # model_unavailable: the passages only, no generated answer
    )
    model: str | None = None  # which model wrote the answer, when one did
    check: CitationCheck | None = None  # each sentence checked against its sources
