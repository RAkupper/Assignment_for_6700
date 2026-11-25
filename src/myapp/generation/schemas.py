"""API request and answer shapes for retrieval-grounded generation."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class Answer(BaseModel):
    """An answer with the passages it cites; citation [1] is sources[0]."""

    answer: str
    # Citation [1] corresponds to sources[0]; text is the excerpt sent to the LLM.
    sources: list[Hit]
    status: Literal["answered", "insufficient_evidence", "model_unavailable"] = (
        "answered"  # model_unavailable: the passages only, no generated answer
    )
