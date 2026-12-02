"""API integration with the actual team loader/searcher and in-memory Qdrant.

Only model inference is fake; there are no model downloads or external services.
"""

import json
import threading
import warnings
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

from myapp import app as app_module
from myapp.app import app, get_generation_service, get_model_client
from myapp.generation.schemas import QuestionRequest
from myapp.generation.service import (
    MODEL_UNAVAILABLE,
    GenerationService,
    GenerationSettings,
    _evidence,
    excerpt,
    visa_notes,
)
from myapp.model_client import (
    EchoModelClient,
    ModelClientError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from myapp.observability import setup_logging
from myapp.vectordb.loader import build, point_id
from myapp.vectordb.search import Hit, Searcher, SearchSettings, SubParagraph
from tests.fakes import FakeModelClient
from tests.vectordb.conftest import FakeEncoder, make_catalog


@pytest.fixture
def generation(tmp_path: Path) -> Iterator[GenerationService]:
    catalog = make_catalog(
        tmp_path / "catalog.sqlite",
        provisions=[
            ("TEST-1", "ecfr", "Fixture > Student employment", "regulation", '["F-1"]'),
            ("TEST-2", "sevp", "Fixture > Guidance", "guidance", '["J-1"]'),
            ("TEST-P", "federal_register", "Fixture proposal", "rulemaking", '["F-1"]'),
        ],
        versions=[
            (
                "TEST-1",
                1,
                "Historical fixture: student employment Form I-983.",
                "superseded",
                "2020-01-01",
                "2024-01-01",
            ),
            (
                "TEST-1",
                2,
                "Current fixture: student employment Form I-983.",
                "in_force",
                "2024-01-01",
                None,
            ),
            (
                "TEST-2",
                1,
                "Fixture guidance about exchange visitor employment.",
                "in_force",
                "2020-01-01",
                None,
            ),
            (
                "TEST-P",
                1,
                "Fixture proposed employment changes.",
                "proposed",
                None,
                None,
            ),
        ],
    )
    client = QdrantClient(location=":memory:")
    encoder = FakeEncoder()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        build(client, encoder, catalog, "provisions", activate=True)
    # The production cutoff is calibrated for BGE, not this bag-of-words fake.
    searcher = Searcher(
        client,
        encoder,
        "provisions",
        SearchSettings(_env_file=None, min_relevance=0.0),
    )
    service = GenerationService(searcher, GenerationSettings(_env_file=None))
    yield service
    service.close()


@pytest.fixture
def api(
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, FakeModelClient]]:
    # Startup stays offline; requests use the team's real Searcher from the fixture.
    monkeypatch.setattr(
        app_module,
        "generation_settings",
        GenerationSettings(
            _env_file=None,
            enabled=False,
        ),
    )
    model = FakeModelClient(answer="Fixture answer [1].")
    app.dependency_overrides[get_generation_service] = lambda: generation
    app.dependency_overrides[get_model_client] = lambda: model
    try:
        with TestClient(app) as client:
            yield client, model
    finally:
        app.dependency_overrides.clear()


def test_ask_retrieves_and_sends_evidence_to_existing_llm(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    response = client.post("/ask", json={"question": "Form I-983", "k": 1})
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Fixture answer [1]."
    assert body["sources"][0]["provision_id"] == "TEST-1"
    assert "relevance" in body["sources"][0]
    assert "is_demo" not in body
    prompt = model.prompts[0]
    assert "[1] TEST-1 (" in prompt
    assert f"Text: {body['sources'][0]['text']}" in prompt
    assert "Current fixture" in prompt
    assert prompt.rstrip().endswith('Question: "Form I-983"\nAnswer:')


def test_uncited_answer_is_returned_without_retry_or_rejection(
    generation: GenerationService,
) -> None:
    model = FakeModelClient(answer="A prototype response without inline references.")
    result = generation.ask(QuestionRequest(question="Form I-983", k=1), model)
    assert result.answer == model.answer
    assert result.status == "answered"
    assert result.sources
    assert len(model.prompts) == 1


def test_the_answer_is_tidied_before_it_is_checked(
    generation: GenerationService,
) -> None:
    model = FakeModelClient(answer="Fixture answer.\n\n[1]")
    result = generation.ask(QuestionRequest(question="Form I-983", k=1), model)
    assert result.answer == "Fixture answer. [1]"
    assert result.check is not None
    assert result.check.checks[0].sources == [1]


def test_parent_context_reaches_generation_prompt(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
) -> None:
    lead = "Parent fixture: these conditions apply only to enrolled students."
    generation.searcher.client.set_payload(
        "provisions_v1",
        {"parent_text": lead},
        points=[point_id("TEST-1", 2, 0)],
        wait=True,
    )
    client, model = api
    response = client.post("/ask", json={"question": "Form I-983", "k": 1})
    assert response.status_code == 200
    assert f"Lead-in: {lead}" in model.prompts[0]
    assert response.json()["sources"][0]["parent_text"] == lead


def test_retrieve_and_ask_share_filters_and_historical_results(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    request = {
        "question": "student employment",
        "as_of": "2023-06-01",
        "visa_type": "F-1",
        "sources": ["ecfr"],
    }
    retrieved = client.post("/retrieve", json=request)
    assert retrieved.status_code == 200
    assert model.prompts == []
    assert len(retrieved.json()) == 1
    assert "Historical fixture" in retrieved.json()[0]["text"]
    response = client.post("/ask", json=request)
    assert response.json()["sources"] == retrieved.json()
    assert "Requested date: 2023-06-01" in model.prompts[0]
    assert "status today:" in model.prompts[0]


def test_proposals_are_opt_in_and_labeled_in_prompt(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    request = {"question": "employment", "sources": ["federal_register"]}
    assert client.post("/ask", json=request).json()["sources"] == []
    assert model.prompts == []
    body = client.post("/ask", json={**request, "include_proposed": True}).json()
    assert body["sources"][0]["status"] == "proposed"
    assert "Label proposed rules as proposals" in model.prompts[0]


def test_empty_search_does_not_call_model(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    body = client.post(
        "/ask",
        json={
            "question": "employment",
            "sources": ["uscis_policy_manual"],
        },
    ).json()
    assert body["sources"] == []
    assert "Insufficient evidence" in body["answer"]
    assert "DSO" in body["answer"]
    assert model.prompts == []


def test_model_reads_an_excerpt_but_the_user_gets_the_full_passage(
    generation: GenerationService,
) -> None:
    generation.settings.max_context_chars = 20
    model = FakeModelClient()
    result = generation.ask(QuestionRequest(question="Form I-983", k=1), model)
    full = result.sources[0].text
    assert len(full) > 20  # #47.3: the page shows the whole passage
    assert f"Text: {full[:20]}\n[excerpt truncated]" in model.prompts[0]


@pytest.mark.parametrize(
    "body",
    [
        {"question": " "},
        {"question": "test", "k": 0},
        {"question": "test", "visa_type": "invalid"},
        {"question": "test", "as_of": "not-a-date"},
        {"question": "?"},  # #48.9: no words, no search
        {"question": "Can I work?", "as_of": "2099-01-01"},  # #49.8: no future rules
    ],
)
def test_bad_questions_are_rejected(
    api: tuple[TestClient, FakeModelClient],
    body: dict[str, object],
) -> None:
    client, model = api
    assert client.post("/ask", json=body).status_code == 422
    assert model.prompts == []


def test_disabled_generation_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        app_module,
        "generation_settings",
        GenerationSettings(
            _env_file=None,
            enabled=False,
        ),
    )
    with TestClient(app) as client:
        assert client.post("/ask", json={"question": "test"}).status_code == 503
        assert client.get("/health").status_code == 200


def test_qdrant_failure_becomes_503(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args: object, **kwargs: object) -> list[object]:
        raise ResponseHandlingException(ConnectionError("offline"))

    monkeypatch.setattr(generation.searcher, "search", fail)
    client, model = api
    setup_logging(json_lines=True)
    capsys.readouterr()
    response = client.post("/ask", json={"question": "test"})
    assert "ResponseHandlingException" in capsys.readouterr().err  # why, for us
    assert response.status_code == 503  # nothing to show without retrieval
    assert "search index is not available" in response.json()["detail"]
    assert response.headers["Retry-After"] == "30"
    assert model.prompts == []


@pytest.mark.parametrize(
    "error",
    [
        ModelTimeoutError("timed out"),
        ModelUnavailableError("could not reach model server"),
        ModelClientError("unexpected response"),
    ],
)
def test_model_failure_still_returns_the_evidence(
    api: tuple[TestClient, FakeModelClient], error: Exception
) -> None:
    """Retrieval worked, so the user gets the passages and a plain explanation."""
    client, model = api
    model.error = error

    response = client.post("/ask", json={"question": "Form I-983"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "model_unavailable"
    assert body["answer"] == MODEL_UNAVAILABLE
    assert body["sources"]
    assert (
        body["sources"]
        == client.post("/retrieve", json={"question": "Form I-983"}).json()
    )


def test_searcher_is_created_once_and_closed(
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[GenerationSettings] = []
    closed: list[bool] = []

    def create(settings: GenerationSettings) -> GenerationService:
        built.append(settings)
        return generation

    monkeypatch.setattr(GenerationService, "from_settings", staticmethod(create))
    monkeypatch.setattr(generation, "close", lambda: closed.append(True))
    monkeypatch.setattr(
        app_module,
        "generation_settings",
        GenerationSettings(
            _env_file=None,
            enabled=True,
        ),
    )
    with TestClient(app) as client:
        for _ in range(2):
            assert (
                client.post(
                    "/retrieve",
                    json={"question": "Form I-983"},
                ).status_code
                == 200
            )
        assert app.state.generation is generation
        assert closed == []
    assert len(built) == 1
    assert closed == [True]
    assert app.state.generation is None


def test_health_stays_available_during_generation(
    api: tuple[TestClient, FakeModelClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, model = api
    started, release = threading.Event(), threading.Event()

    def slow_generate(prompt: str) -> str:
        started.set()
        assert release.wait(timeout=5)
        return "Fixture answer [1]."

    monkeypatch.setattr(model, "generate", slow_generate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        answer = pool.submit(client.post, "/ask", json={"question": "Form I-983"})
        try:
            assert started.wait(timeout=5)
            health = pool.submit(client.get, "/health")
            assert health.result(timeout=2).status_code == 200
        finally:
            release.set()
        assert answer.result(timeout=5).status_code == 200


@pytest.fixture
def ready_api(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[TestClient, FakeModelClient]:
    # The normal API fixture skips startup model loading; install its real searcher
    # in app state so /ready checks the same state that production startup creates.
    monkeypatch.setattr(app_module.generation_settings, "enabled", True)
    app.state.generation = generation
    return api


def test_ready_accepts_loaded_index_without_running_inference(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_inference(*args: object, **kwargs: object) -> None:
        raise AssertionError("readiness must not run embeddings")

    monkeypatch.setattr(
        generation.searcher.encoder, "embed_query", unexpected_inference
    )
    client, model = ready_api
    assert client.get("/ready").json() == {
        "status": "ready",
        "data_as_of": None,  # the fixture catalog has no eCFR snapshot dates
        "checked_on": None,
    }
    assert model.pings == 1
    assert model.prompts == []


def test_ready_rejects_unactivated_index(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
) -> None:
    generation.searcher.client.update_collection_aliases(
        [
            models.DeleteAliasOperation(
                delete_alias=models.DeleteAlias(alias_name="provisions")
            )
        ]
    )
    client, _ = ready_api
    response = client.get("/ready")
    assert response.status_code == 503
    assert "not activated" in response.json()["detail"]
    assert client.get("/health").status_code == 200


def test_ready_rejects_empty_index(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
) -> None:
    generation.searcher.client.delete(
        "provisions_v1",
        models.FilterSelector(filter=models.Filter()),
        wait=True,
    )
    client, _ = ready_api
    response = client.get("/ready")
    assert response.status_code == 503
    assert "empty" in response.json()["detail"]


@pytest.mark.parametrize("fault", ["dimensions", "sparse", "distance", "red"])
def test_ready_rejects_incompatible_or_failed_collection(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    client = generation.searcher.client
    info = client.get_collection("provisions_v1").model_copy(deep=True)
    vectors = info.config.params.vectors
    assert isinstance(vectors, dict)
    if fault == "dimensions":
        vectors["dense"].size += 1
    elif fault == "distance":
        vectors["dense"].distance = models.Distance.DOT
    elif fault == "sparse":
        info.config.params.sparse_vectors = None
    else:
        info.status = models.CollectionStatus.RED
    monkeypatch.setattr(client, "get_collection", lambda *args, **kwargs: info)
    api_client, _ = ready_api
    assert api_client.get("/ready").status_code == 503


@pytest.mark.parametrize("payload", [{"embed_model": "other-model"}, {"text": None}])
def test_ready_rejects_wrong_model_or_missing_evidence(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    payload: dict[str, object],
) -> None:
    client = generation.searcher.client
    first = client.scroll("provisions_v1", limit=1)[0][0]
    client.set_payload("provisions_v1", payload, points=[first.id], wait=True)
    api_client, _ = ready_api
    assert api_client.get("/ready").status_code == 503


def test_ready_reports_qdrant_connection_failure(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def offline(*args: object, **kwargs: object) -> None:
        raise ResponseHandlingException(ConnectionError("offline"))

    monkeypatch.setattr(generation.searcher.client, "get_aliases", offline)
    client, model = ready_api
    response = client.get("/ready")
    assert response.status_code == 503
    assert "Qdrant readiness check failed" in response.json()["detail"]
    assert client.get("/health").status_code == 200
    assert model.prompts == []


def test_ready_rejects_missing_generation_state(
    ready_api: tuple[TestClient, FakeModelClient],
) -> None:
    app.state.generation = None
    client, _ = ready_api
    assert client.get("/ready").status_code == 503


def test_ready_rejects_uninitialized_encoder(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(generation.searcher.encoder, "dim", 0)
    client, _ = ready_api
    response = client.get("/ready")
    assert response.status_code == 503
    assert "encoder is not initialized" in response.json()["detail"]


def test_ready_rejects_echo_for_enabled_generation(
    ready_api: tuple[TestClient, FakeModelClient],
) -> None:
    app.dependency_overrides[get_model_client] = EchoModelClient
    client, _ = ready_api
    response = client.get("/ready")
    assert response.status_code == 503
    assert "real model backend" in response.json()["detail"]


def test_health_stays_available_during_readiness_probe(
    ready_api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = ready_api
    started, release = threading.Event(), threading.Event()

    def slow_check() -> None:
        started.set()
        assert release.wait(timeout=5)

    monkeypatch.setattr(generation, "check_ready", slow_check)
    with ThreadPoolExecutor(max_workers=2) as pool:
        ready = pool.submit(client.get, "/ready")
        try:
            assert started.wait(timeout=5)
            health = pool.submit(client.get, "/health")
            assert health.result(timeout=2).status_code == 200
        finally:
            release.set()
        assert ready.result(timeout=5).status_code == 200


def _held_api(
    generation: GenerationService,
    model: FakeModelClient,
    monkeypatch: pytest.MonkeyPatch,
    max_concurrent: int,
    queue_timeout_s: float,
) -> tuple[threading.Event, threading.Event]:
    started, release = threading.Event(), threading.Event()
    generation.settings = GenerationSettings(
        _env_file=None, max_concurrent=max_concurrent, queue_timeout_s=queue_timeout_s
    )
    generation._slots = threading.BoundedSemaphore(max_concurrent)

    def held_generate(prompt: str) -> str:
        started.set()
        assert release.wait(timeout=5)
        return "Fixture answer [1]."

    monkeypatch.setattr(model, "generate", held_generate)
    return started, release


def test_busy_slots_return_evidence_without_calling_the_model(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, model = api
    started, release = _held_api(generation, model, monkeypatch, 1, 0.05)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, "/ask", json={"question": "Form I-983"})
        try:
            assert started.wait(timeout=5)
            busy = client.post("/ask", json={"question": "Form I-983"})
            assert busy.status_code == 200
            assert busy.json()["status"] == "model_unavailable"
            assert busy.json()["sources"]
            assert client.post("/retrieve", json={"question": "Form I-983"}).is_success
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200


def test_waiting_request_gets_a_freed_slot(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, model = api
    started, release = _held_api(generation, model, monkeypatch, 1, 5.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, "/ask", json={"question": "Form I-983"})
        assert started.wait(timeout=5)
        second = pool.submit(client.post, "/ask", json={"question": "Form I-983"})
        release.set()
        assert first.result(timeout=5).status_code == 200
        assert second.result(timeout=5).status_code == 200


def test_failed_generation_frees_its_slot(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
) -> None:
    client, model = api
    generation.settings = GenerationSettings(
        _env_file=None, max_concurrent=1, queue_timeout_s=0.05
    )
    generation._slots = threading.BoundedSemaphore(1)
    model.error = ModelTimeoutError("timed out")
    failed = client.post("/ask", json={"question": "Form I-983"})
    assert failed.json()["status"] == "model_unavailable"
    model.error = None
    answered = client.post("/ask", json={"question": "Form I-983"})
    assert answered.json()["status"] == "answered"


def test_not_covered_answer_does_not_wait_for_a_busy_slot(
    api: tuple[TestClient, FakeModelClient],
    generation: GenerationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, model = api
    started, release = _held_api(generation, model, monkeypatch, 1, 5.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, "/ask", json={"question": "Form I-983"})
        try:
            assert started.wait(timeout=5)
            empty = client.post(
                "/ask",
                json={"question": "employment", "sources": ["uscis_policy_manual"]},
            )
            assert empty.status_code == 200
            assert empty.json()["status"] == "insufficient_evidence"
            assert first.running()
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200


@pytest.mark.parametrize(
    ("question", "visa_type", "expected"),
    [
        ("Can an F-4 visa holder apply for STEM OPT?", "F-1", "F-4, which is not"),
        ("Can a J3 work?", None, "J-3, which is not"),
        ("Can an M-1 student work?", "F-1", "asks about M-1; answer for M-1"),
    ],
)
def test_visa_notes_flag_classes_the_model_would_guess_about(
    question: str, visa_type: str | None, expected: str
) -> None:
    assert any(expected in note for note in visa_notes(question, visa_type))


@pytest.mark.parametrize(
    "question",
    [
        "Do I need an I-20 and Form I-983?",
        "Can I switch from F-1 to H-1B?",
        "Can an F-3 border commuter work?",
        "Can my F-2 spouse study?",
    ],
)
def test_visa_notes_leave_real_classes_and_forms_alone(question: str) -> None:
    assert not any("not a visa class" in n for n in visa_notes(question, "F-1"))


def test_prompt_states_the_asker_visa_and_numbers_every_source(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    client.post("/ask", json={"question": "student employment", "visa_type": "F-1"})
    prompt = model.prompts[0]
    assert "The asker's visa, chosen on the page: F-1." in prompt
    assert "End every sentence with the number of the source" in prompt
    assert "do not number the sentences" in prompt
    assert "The only source number you may cite is [1]." in prompt  # one hit here


@pytest.mark.parametrize(
    ("valid_from", "valid_to", "expected"),
    [
        (None, None, "status today: superseded)"),
        ("2023-04-01T00:00:00Z", None, "in force from 2023-04-01)"),
        (None, "2024-01-01T00:00:00Z", "superseded; in force until 2024-01-01)"),
        (
            "2020-01-01T00:00:00Z",
            "2024-01-01T00:00:00Z",
            "in force from 2020-01-01; in force until 2024-01-01)",
        ),
    ],
)
def test_evidence_header_dates_read_correctly(
    valid_from: str | None, valid_to: str | None, expected: str
) -> None:
    hit = Hit(
        provision_id="8 CFR 214.2(f)(9)(i)",
        score=1.0,
        relevance=0.8,
        heading_path="",
        parent_text="",
        text="On-campus employment.",
        source="ecfr",
        authority="regulation",
        status="superseded",
        visa_types=["F-1"],
        valid_from=valid_from,
        valid_to=valid_to,
    )
    assert expected in _evidence(1, hit, truncated=False).splitlines()[0]


def slo_events(good: str) -> float:
    """How many /ask requests have been judged good or bad so far."""
    return REGISTRY.get_sample_value("app_ask_slo_events_total", {"good": good}) or 0.0


def test_ask_logs_ids_and_timings_but_never_the_question_or_answer(
    api: tuple[TestClient, FakeModelClient], capsys: pytest.CaptureFixture[str]
) -> None:
    client, _ = api
    setup_logging(json_lines=True)
    capsys.readouterr()
    response = client.post("/ask", json={"question": "Form I-983 secret-words"})
    err = capsys.readouterr().err
    lines = [json.loads(x) for x in err.splitlines() if x.startswith("{")]
    rid = response.headers["X-Request-ID"]
    by_message = {x["message"]: x for x in lines}
    assert by_message["request"]["answer_status"] == "answered"
    assert by_message["retrieval"]["hits"] >= 1
    assert {x["request_id"] for x in lines} == {rid}  # the worker thread keeps it
    assert "secret-words" not in err and "Fixture answer" not in err


def test_ask_outcomes_are_counted_against_the_slo(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, model = api
    good, bad = slo_events("true"), slo_events("false")
    answered = REGISTRY.get_sample_value("app_answers_total", {"status": "answered"})
    client.post("/ask", json={"question": "Form I-983"})
    model.error = ModelTimeoutError("timed out")
    client.post("/ask", json={"question": "Form I-983"})
    client.post("/ask", json={"question": ""})  # 422: the caller's mistake
    assert slo_events("true") == good + 1
    assert slo_events("false") == bad + 1  # evidence only counts against it
    after = REGISTRY.get_sample_value("app_answers_total", {"status": "answered"})
    assert after == (answered or 0.0) + 1


def test_a_date_a_day_ahead_is_allowed_for_other_time_zones() -> None:
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    assert QuestionRequest(question="Can I work?", as_of=tomorrow).as_of == tomorrow


def test_why_a_question_was_refused_is_in_the_422(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, _ = api
    detail = client.post("/ask", json={"question": "?"}).json()["detail"]
    assert "at least one word" in detail[0]["msg"]


def test_each_answer_says_how_its_sentences_check_out(
    api: tuple[TestClient, FakeModelClient],
) -> None:
    client, _ = api
    body = client.post("/ask", json={"question": "Form I-983", "k": 1}).json()
    assert body["check"] == {
        "sentences": 1,
        "supported": 1,
        "checks": [
            {
                "text": "Fixture answer [1].",
                "sources": [1],
                "problem": None,
                "detail": "",
            }
        ],
    }
    assert body["model"] is None  # a fake client has no model name


def _long_hit(text: str, matched: str, children: list[str]) -> Hit:
    return Hit(
        provision_id="8 CFR 214.2(f)(10)",
        score=1.0,
        relevance=1.0,
        heading_path="(10) Practical training",
        parent_text="",
        text=text,
        source="ecfr",
        authority="regulation",
        status="in_force",
        visa_types=["F-1"],
        valid_from=None,
        valid_to=None,
        matched_text=matched,
        children=[
            SubParagraph(provision_id=f"c{i}", label=f"({i})", text=t)
            for i, t in enumerate(children)
        ],
    )


def test_the_excerpt_is_cut_around_the_part_that_matched() -> None:
    text = "start " * 300 + "TWELVE MONTHS of training. " + "end " * 300
    cut, truncated = excerpt(_long_hit(text, "TWELVE MONTHS of training.", []), 400)
    assert "TWELVE MONTHS" in cut.text and cut.text.startswith("... ")
    assert truncated and len(cut.text) <= 404


def test_subparagraphs_reach_the_prompt_within_the_budget() -> None:
    hit = _long_hit("Two types are:", "", ["Curricular.", "Optional." * 50])
    cut, truncated = excerpt(hit, 60)
    block = _evidence(1, cut, truncated)
    assert "Subparagraphs:\n(0): Curricular.\n(1): Optional." in block
    assert block.endswith("[excerpt truncated]")
