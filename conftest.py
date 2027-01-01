"""Test-session setup shared by subprocess-based integration tests."""

import os
import sys
from collections.abc import Generator, Iterator
from pathlib import Path

import pytest

TEST_SUPPORT = str(Path(__file__).resolve().parent / "tests")
if TEST_SUPPORT not in sys.path:
    sys.path.insert(0, TEST_SUPPORT)


@pytest.fixture(scope="session", autouse=True)
def shared_publication_registry(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keep cooperating tests and subprocesses in one explicitly configured registry."""
    previous = os.environ.get("GEOPRODUCT_PUBLISH_STATE")
    if previous is None:
        os.environ["GEOPRODUCT_PUBLISH_STATE"] = str(tmp_path_factory.mktemp("publication-state"))
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("GEOPRODUCT_PUBLISH_STATE", None)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Require real link coverage on provisioned Windows runners."""
    report = yield
    if (
        sys.platform == "win32"
        and os.environ.get("GEOPRODUCT_REQUIRE_LINKS") == "1"
        and report.skipped
        and any(word in str(report.longrepr).lower() for word in ("symlink", "symbolic link"))
    ):
        report.outcome = "failed"
        report.longrepr = (
            f"Windows runner must support symlinks for {item.nodeid}: {report.longrepr}"
        )
    return report
