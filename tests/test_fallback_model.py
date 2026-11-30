"""The class model is tried first and the local one answers when it is down."""

from prometheus_client import REGISTRY

from myapp.config import ModelSettings, Settings
from myapp.model_client import (
    FallbackModelClient,
    ModelUnavailableError,
    OpenAICompatibleClient,
    answered_by,
    build_model_client,
)
from tests.fakes import FakeModelClient


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def fallbacks() -> float:
    return REGISTRY.get_sample_value("app_model_fallbacks_total") or 0.0


def test_primary_answers_while_it_is_up() -> None:
    client = FallbackModelClient(
        FakeModelClient("big"), FakeModelClient("small"), 60, names=("14B", "1.5B")
    )
    assert client.generate("q") == "big"
    assert answered_by(client) == "14B"


def test_a_failed_primary_is_skipped_until_the_cooldown_ends() -> None:
    clock = Clock()
    primary = FakeModelClient(error=ModelUnavailableError("down"))
    local = FakeModelClient("small")
    client = FallbackModelClient(primary, local, 60, names=("14B", "1.5B"), clock=clock)
    before = fallbacks()
    assert client.generate("q") == "small"
    assert answered_by(client) == "1.5B"
    client.generate("q")  # within the cooldown: the primary is not asked again
    assert (len(primary.prompts), len(local.prompts)) == (1, 2)
    clock.now = 61
    client.generate("q")
    assert len(primary.prompts) == 2
    assert fallbacks() - before == 3


def test_ready_depends_on_the_fallback_only() -> None:
    down = FakeModelClient(ping_error=ModelUnavailableError("down"))
    FallbackModelClient(down, FakeModelClient(), 60).ping()  # no error


def test_built_only_when_a_primary_is_configured() -> None:
    local = Settings(
        llm=ModelSettings(provider="openai", base_url="http://llm:8080/v1")
    )
    assert isinstance(build_model_client(local), OpenAICompatibleClient)
    both = Settings(
        llm=ModelSettings(
            provider="openai",
            base_url="http://llm:8080/v1",
            primary_base_url="http://10.1.82.181:8000/v1",
        )
    )
    client = build_model_client(both)
    assert isinstance(client, FallbackModelClient)
    primary = client.primary
    assert isinstance(primary, OpenAICompatibleClient)
    assert primary.settings.model == "Qwen/Qwen2.5-14B-Instruct-AWQ"
    assert primary.settings.max_retries == 0
    client.close()
