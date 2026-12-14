import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from app.llm import FakeLLM, carregar_indice  # noqa: E402
from app.main import criar_app  # noqa: E402

AMOSTRAS = RAIZ / "app" / "amostras"


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    for var in ("PLANILHA_ARQUIVO", "GOOGLE_SHEET_ID", "GOOGLE_CREDENTIALS_FILE", "RATE_LIMIT_MAX", "MAX_UPLOAD_MB"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "fake")


@pytest.fixture
def indice():
    return {i["id"]: i for i in carregar_indice()}


@pytest.fixture
def cliente():
    return TestClient(criar_app(FakeLLM()))


def bytes_amostra(arquivo: str) -> bytes:
    return (AMOSTRAS / arquivo).read_bytes()
