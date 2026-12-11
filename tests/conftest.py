"""Shared temporary seeded world for offline integration tests."""
import pytest
from disruption_desk.seed_data import generate_world
@pytest.fixture(autouse=True)
def force_offline_llm(monkeypatch):
    """Pin tests to MockLLM even when a developer has real-provider settings in .env."""
    monkeypatch.setenv('LLM_PROVIDER','mock')

@pytest.fixture
def db_path(tmp_path): return generate_world(db_path=tmp_path/'world.sqlite')
