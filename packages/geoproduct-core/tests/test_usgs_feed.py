"""Offline contract tests for the registered USGS summary-feed connector."""

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from geoproduct.acquisition import execute_offline, execute_source, read_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.errors import GeoProductError
from geoproduct.fetch import Fetched, Fetcher
from geoproduct.schemas.errors import ErrorCode
from geoproduct.source_registry import SourceRegistry, UsageRequest
from geoproduct.source_snapshots import snapshot_source
from geoproduct.usgs_feed import USGSEarthquakeConnector

from .test_local_geojson import local_setup

URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson"


def setup_feed(tmp_path: Path) -> tuple[Path, ExecutionRequest, bytes]:
    project, request, raw = local_setup(tmp_path)
    spec_path = project / "metadata" / "project.json"
    spec = json.loads(spec_path.read_text())
    spec["offline"] = False
    spec["external_services"] = "allowed"
    spec_path.write_text(json.dumps(spec))
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source.update(connector="usgs-earthquake-feed", category="earthquakes", location=URL)
    path.write_text(json.dumps(source))
    request.connector_id = "usgs-earthquake-feed"
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request, raw


def fetched(raw: bytes, url: str = URL) -> Fetched:
    return Fetched(
        url=url,
        content_type="application/geo+json",
        kind="geojson",
        body=raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        retrieved_at=datetime.now(UTC),
        text=None,
    )


def test_registered_feed_to_verified_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, raw = setup_feed(tmp_path)
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        assert self.max_bytes == request.max_bytes
        assert self.timeout_s <= request.deadline_seconds
        return fetched(raw)

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    usage = UsageRequest(attribution_provided=True)
    offline = execute_offline(project, request, usage)
    assert offline.error is not None
    assert offline.error.code == "network_not_allowed"
    result = execute_source(project, request, usage)
    assert result.status == "succeeded"
    assert result.artifact_id is not None
    assert calls == [URL]
    artifact = read_artifact(project, result.artifact_id)
    assert artifact.provenance.policy["allowed"] is True
    assert artifact.provenance_evidence is not None
    assert artifact.provenance_evidence.input_checksum == hashlib.sha256(raw).hexdigest()
    assert artifact.provenance_evidence.processing_parameters["retrieval"]["url"] == URL
    assert artifact.qa_evidence is not None
    assert artifact.qa_evidence.passed
    assert execute_source(project, request, usage).artifact_id == result.artifact_id
    assert calls == [URL]


@pytest.mark.parametrize("field", ["coverage_start", "coverage_end"])
def test_temporal_coverage_dates_refuse_network_before_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    project, request, raw = setup_feed(tmp_path)
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source[field] = "2020-01-01"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        return fetched(raw)

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    result = execute_source(project, request, UsageRequest(attribution_provided=True))
    assert result.error is not None
    assert result.error.code == "temporal_review_required"
    assert calls == []
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


@pytest.mark.parametrize(
    "case", ["policy", "digest", "url", "size", "invalid", "cancel", "timeout", "publish"]
)
def test_feed_failures_do_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    project, request, raw = setup_feed(tmp_path)
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        if case == "timeout":
            raise GeoProductError(ErrorCode.timeout, "deadline")
        return fetched(
            b"different" if case in {"digest", "invalid"} else raw,
            "https://example.com/data.geojson" if case == "url" else URL,
        )

    if case == "invalid":
        registry = SourceRegistry(tmp_path / "registry")
        path = registry.root / "example.json"
        source = json.loads(path.read_text())
        source["metadata"]["sha256"] = hashlib.sha256(b"different").hexdigest()
        path.write_text(json.dumps(source))
        request.snapshot_digest = snapshot_source(project, registry, "example").digest
    if case == "size":
        request.max_bytes = 10
    monkeypatch.setattr(Fetcher, "fetch", fetch)
    if case == "publish":

        def fail_publication(*args: Any, **kwargs: Any) -> None:
            raise OSError("injected publication failure")

        monkeypatch.setattr("geoproduct.acquisition.Workspace.publish_files", fail_publication)
    result = execute_source(
        project,
        request,
        UsageRequest(attribution_provided=case != "policy"),
        cancelled=lambda: case == "cancel",
    )
    assert result.status == "failed"
    assert result.error is not None
    assert (
        result.error.code
        == {
            "policy": "policy_rejected",
            "digest": "source_digest_mismatch",
            "url": "invalid_source_location",
            "size": "too_large",
            "invalid": "invalid_source_data",
            "cancel": "cancelled",
            "timeout": "timeout",
            "publish": "acquisition_failed",
        }[case]
    )
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
    if case in {"policy", "cancel"}:
        assert calls == []


def test_cli_requires_network_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from geoproduct.cli import main

    project, request, raw = setup_feed(tmp_path)
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    request_file = tmp_path / "usgs-request.json"
    request_file.write_text(request.model_dump_json())
    args = ["--workspace", str(project.parent.parent), "acquire", project.name, str(request_file)]
    args.extend(["--usage", '{"attribution_provided":true}'])
    assert main(args) != 0
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "network_not_allowed"
    assert main([*args, "--allow-network"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "succeeded"


def test_network_artifact_cannot_claim_legacy_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, raw = setup_feed(tmp_path)
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    result = execute_source(project, request, UsageRequest(attribution_provided=True))
    assert result.artifact_id is not None
    path = project / "data" / "artifacts" / f"{result.artifact_id}.json"
    payload = json.loads(path.read_text())
    payload["schema_version"] = "geoproduct-artifact/v2"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="provenance acquisition constraints mismatch"):
        read_artifact(project, result.artifact_id)


def capture_setup(tmp_path: Path) -> tuple[Path, ExecutionRequest, bytes]:
    project, request, raw = setup_feed(tmp_path)
    registry = SourceRegistry(tmp_path / "registry")
    path = registry.root / "example.json"
    source = json.loads(path.read_text())
    source["metadata"].pop("sha256")
    source["metadata"]["snapshot_mode"] = "capture"
    path.write_text(json.dumps(source))
    request.snapshot_digest = snapshot_source(project, registry, "example").digest
    return project, request, raw


def test_existing_connector_execute_returns_three_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, raw = capture_setup(tmp_path)
    source = SourceRegistry(tmp_path / "registry").get("example")
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    data, digest, retrieval = USGSEarthquakeConnector().execute(source, 100_000, 10, lambda: False)
    assert data == json.loads(raw)
    assert digest == hashlib.sha256(raw).hexdigest()
    assert retrieval["url"] == URL


def test_changing_feed_is_captured_and_reopened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, first = capture_setup(tmp_path)
    changed = json.loads(first)
    changed["features"][0]["properties"]["name"] = "new observation"
    second = json.dumps(changed).encode()
    responses = iter([first, second])
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        return fetched(next(responses))

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    usage = UsageRequest(attribution_provided=True)
    result = execute_source(project, request, usage)
    assert result.artifact_id is not None
    original = read_artifact(project, result.artifact_id)
    assert original.provenance_evidence is not None
    original_evidence = original.provenance_evidence
    assert original_evidence.input_checksum == hashlib.sha256(first).hexdigest()
    assert (
        base64.b64decode(original_evidence.processing_parameters["captured_input_base64"]) == first
    )
    assert execute_source(project, request, usage).artifact_id == result.artifact_id
    assert len(calls) == 1
    from uuid import uuid4

    request.request_id = f"request_{uuid4().hex}"
    newer_result = execute_source(project, request, usage)
    assert newer_result.artifact_id is not None
    newer = read_artifact(project, newer_result.artifact_id)
    assert newer.provenance_evidence is not None
    assert newer.provenance_evidence.input_checksum == hashlib.sha256(second).hexdigest()
    assert newer.snapshot_digest == original.snapshot_digest
    assert newer.artifact_id != original.artifact_id
    assert read_artifact(project, original.artifact_id) == original
    assert len(calls) == 2


@pytest.mark.parametrize("case", ["missing", "changed", "invalid_base64", "hash"])
def test_captured_evidence_tampering_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    project, request, raw = capture_setup(tmp_path)
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    result = execute_source(project, request, UsageRequest(attribution_provided=True))
    assert result.artifact_id is not None
    path = project / "data" / "artifacts" / f"{result.artifact_id}.json"
    payload = json.loads(path.read_text())
    evidence = payload["provenance_evidence"]
    parameters = evidence["processing_parameters"]
    if case == "missing":
        del parameters["captured_input_base64"]
    elif case == "changed":
        parameters["captured_input_base64"] = base64.b64encode(b"{}").decode()
    elif case == "invalid_base64":
        parameters["captured_input_base64"] = "not-base64!"
    else:
        evidence["input_checksum"] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match=r"provenance|captured"):
        read_artifact(project, result.artifact_id)


@pytest.mark.parametrize("case", ["policy", "size", "cancel", "conflicting_mode"])
def test_capture_fails_safely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    project, request, raw = capture_setup(tmp_path)
    calls: list[str] = []

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        calls.append(url)
        return fetched(raw)

    if case == "size":
        request.max_bytes = 10
    if case == "conflicting_mode":
        registry = SourceRegistry(tmp_path / "registry")
        path = registry.root / "example.json"
        source = json.loads(path.read_text())
        source["metadata"]["sha256"] = hashlib.sha256(raw).hexdigest()
        path.write_text(json.dumps(source))
        request.snapshot_digest = snapshot_source(project, registry, "example").digest
    monkeypatch.setattr(Fetcher, "fetch", fetch)
    result = execute_source(
        project,
        request,
        UsageRequest(attribution_provided=case != "policy"),
        cancelled=lambda: case == "cancel",
    )
    assert result.error is not None
    assert (
        result.error.code
        == {
            "policy": "policy_rejected",
            "size": "too_large",
            "cancel": "cancelled",
            "conflicting_mode": "invalid_snapshot_mode",
        }[case]
    )
    if case != "size":
        assert calls == []
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))


def test_capture_publication_failure_preserves_prior_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    project, request, raw = capture_setup(tmp_path)
    monkeypatch.setattr(Fetcher, "fetch", lambda *args, **kwargs: fetched(raw))
    usage = UsageRequest(attribution_provided=True)
    first = execute_source(project, request, usage)
    assert first.artifact_id is not None
    existing = read_artifact(project, first.artifact_id)
    request.request_id = f"request_{uuid4().hex}"

    def fail_publication(*args: Any, **kwargs: Any) -> None:
        raise OSError("injected publication failure")

    monkeypatch.setattr("geoproduct.acquisition.Workspace.publish_files", fail_publication)
    result = execute_source(project, request, usage)
    assert result.error is not None
    assert result.error.code == "acquisition_failed"
    assert read_artifact(project, first.artifact_id) == existing
    assert len(list((project / "data" / "artifacts").glob("artifact_*.json"))) == 1


def test_cancelled_after_capture_does_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, request, raw = capture_setup(tmp_path)
    fetched_response = False

    def fetch(self: Fetcher, url: str, **kwargs: Any) -> Fetched:
        nonlocal fetched_response
        fetched_response = True
        return fetched(raw)

    monkeypatch.setattr(Fetcher, "fetch", fetch)
    result = execute_source(
        project,
        request,
        UsageRequest(attribution_provided=True),
        cancelled=lambda: fetched_response,
    )
    assert result.error is not None
    assert result.error.code == "cancelled"
    assert not list((project / "data" / "artifacts").glob("artifact_*.json"))
