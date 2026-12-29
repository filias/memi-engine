"""Shared fixtures: every test starts from an empty provider registry."""

import pytest

from memi_engine import og, registry


@pytest.fixture(autouse=True)
def clean_registry():
    """Clear the global registry before and after each test."""
    registry.clear()
    yield
    registry.clear()


@pytest.fixture(autouse=True)
def og_disk_cache(tmp_path, monkeypatch):
    """Each test draws its previews into a folder of its own."""
    monkeypatch.setattr(og, "DISK_CACHE", str(tmp_path / "og"))
