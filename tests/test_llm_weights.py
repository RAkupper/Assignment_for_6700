from pathlib import Path

import pytest

from myapp import llm_weights


def test_main_fetches_the_pinned_file_into_the_volume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, str, str, Path]] = []

    def download(repo: str, filename: str, *, revision: str, local_dir: Path) -> str:
        calls.append((repo, filename, revision, local_dir))
        path = Path(local_dir) / filename
        path.write_bytes(b"gguf")
        return str(path)

    monkeypatch.setattr(llm_weights, "hf_hub_download", download)
    llm_weights.main(["--target", str(tmp_path)])

    assert calls == [
        (llm_weights.REPO, llm_weights.FILE, llm_weights.REVISION, tmp_path)
    ]
    assert len(llm_weights.REVISION) == 40  # a commit, not a branch that can move


def test_compose_loads_the_file_llm_weights_writes() -> None:
    compose = Path(__file__).parents[1].joinpath("compose.yml").read_text()
    assert f"{llm_weights.TARGET}/{llm_weights.FILE}" in compose
    assert "- --model-url" not in compose  # starts llama.cpp in router mode


def test_compose_fetches_the_weights_before_llm_starts() -> None:
    import yaml

    compose = yaml.safe_load(
        Path(__file__).parents[1].joinpath("compose.yml").read_text()
    )
    services = compose["services"]
    weights = services["llm-weights"]
    assert weights["command"] == ["python", "-m", "myapp.llm_weights"]
    assert "profiles" not in weights  # so a plain "docker compose up -d" runs it
    assert services["llm"]["depends_on"]["llm-weights"] == {
        "condition": "service_completed_successfully"
    }
