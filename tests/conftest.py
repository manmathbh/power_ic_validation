import pytest

from src.specs import load_config


@pytest.fixture
def config():
    return load_config()
