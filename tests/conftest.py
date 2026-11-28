"""Shared pytest setup: make src/ importable and build the synthetic data once."""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from examiner.datagen import generate_all  # noqa: E402


@pytest.fixture(scope="session")
def data():
    return generate_all(seed=42)
