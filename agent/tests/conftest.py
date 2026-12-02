import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from faktura_core.config import Config  # noqa: E402


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def config() -> Config:
    return Config.load(ROOT / "config")


def load(rel: str | None):
    if rel is None:
        return None
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))
