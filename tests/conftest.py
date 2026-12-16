import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.rag import RAGService  # noqa: E402
from fakes import ScriptedChatModel, WhitespaceTokenCounter, cite_first_source, fake_embeddings  # noqa: E402

COMPANY_TEXT = """Acme Robotics Services

Acme Robotics builds autonomous warehouse robots for logistics companies. Its flagship product is the
PalletPilot robot, which moves pallets safely between storage racks.

Consulting

The consulting team helps manufacturers plan factory automation projects, including layout design and
robot fleet sizing.

Support

Customer support is available through a ticket portal with a guaranteed response within one business day."""


@pytest.fixture
def settings(tmp_path):
    s = Settings()
    s.chroma_dir = tmp_path / "chroma"
    s.knowledge_dir = tmp_path / "knowledge"
    s.knowledge_dir.mkdir()
    s.company_name = "Acme Robotics"
    s.document_chunk_size = 300
    s.document_chunk_overlap = 60
    s.relevance_threshold = 0.2
    return s


@pytest.fixture
def make_rag(settings):
    def _make(llm=None, **kw):
        return RAGService(
            settings,
            fake_embeddings(),
            llm or ScriptedChatModel(responder=cite_first_source),
            token_counter=WhitespaceTokenCounter(),
            **kw,
        )
    return _make


@pytest.fixture
def rag(make_rag):
    return make_rag()


@pytest.fixture
def client(rag):
    with TestClient(create_app(rag)) as c:
        yield c
