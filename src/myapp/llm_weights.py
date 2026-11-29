"""Put the language model's GGUF, at a pinned commit, where llama.cpp loads it.

llama.cpp's own ``--model-url`` cannot pin it here: given no ``-m`` or ``-hf``, the
llama.cpp build in compose.yml starts in router mode and serves whatever model is
in its cache, under another name (0.7.1). So this downloads the file into the
llm-models volume and llama.cpp loads it with ``-m``.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path

from huggingface_hub import hf_hub_download
from huggingface_hub.utils import disable_progress_bars
from loguru import logger

from myapp.observability import setup_logging

REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
REVISION = "91cad51170dc346986eccefdc2dd33a9da36ead9"  # sha256 6a1a2eb6...e9407e
TARGET = Path("/models/pinned")  # compose.yml's -m points at TARGET / FILE


def fetch(target: Path, repo: str, filename: str, revision: str) -> Path:
    """Download one file at a commit into ``target`` and return its path.

    A file already there from the same commit is kept without contacting the Hub,
    so this is quick on every deploy after the first and works offline.
    """
    disable_progress_bars()  # one line per chunk otherwise
    return Path(hf_hub_download(repo, filename, revision=revision, local_dir=target))


def main(argv: Sequence[str] | None = None) -> None:
    """Fetch the pinned GGUF, or another one named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--file", default=FILE)
    parser.add_argument("--revision", default=REVISION)
    parser.add_argument("--target", type=Path, default=TARGET)
    args = parser.parse_args(argv)
    setup_logging(json_lines=False)

    path = fetch(args.target, args.repo, args.file, args.revision)
    logger.info(f"{path} ({path.stat().st_size / 1e9:.2f} GB) at {args.revision[:7]}")


if __name__ == "__main__":
    main()
