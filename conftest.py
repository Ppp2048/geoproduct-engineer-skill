"""Keep each test's publication authority isolated; subprocesses inherit its path."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def publication_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEOPRODUCT_PUBLISH_STATE", str(tmp_path / "publication-state"))
