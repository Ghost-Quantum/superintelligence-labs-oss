"""Shared pytest fixtures."""
import pytest

from packages.memory import EpisodicMemory
from packages.tools import build_default_registry


@pytest.fixture()
def memory():
    mem = EpisodicMemory(":memory:")
    yield mem
    mem.close()


@pytest.fixture()
def registry():
    return build_default_registry()
