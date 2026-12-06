"""Offline source registry, connector and policy tests."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from geoproduct.cli import main
from geoproduct.connector_contract import Connector, ConnectorInfo, ConnectorQuery, ConnectorResult
from geoproduct.project import create_project
from geoproduct.source_registry import (
    LicenceTerms,
    SourceRecord,
    SourceRegistry,
    UsageRequest,
    associate_source,
    check_usage,
    encode_source,
    parse_source,
)

from .test_project import complete


def example() -> SourceRecord:
    return SourceRecord(
        source_id="example",
        name="Example",
        publisher="Example publisher",
        category="roads",
        location="offline fixture",
        licence=LicenceTerms(
            identifier="example-license",
            access="unrestricted",
            credentials="not_applicable",
            attribution="restricted",
            attribution_text="Credit Example",
            commercial="unrestricted",
            redistribution="restricted",
            derivatives="unknown",
        ),
    )


def test_registration_roundtrip_duplicate_and_invalid_records(tmp_path: Path) -> None:
    registry = SourceRegistry(tmp_path)
    source = example()
    registry.register(source)
    assert registry.get("example") == source
    assert registry.list() == [source]
    before = (tmp_path / "example.json").read_bytes()
    with pytest.raises(FileExistsError):
        registry.register(source)
    assert (tmp_path / "example.json").read_bytes() == before
    with pytest.raises(ValueError, match="schema_version"):
        parse_source({"schema_version": "future"})
    with pytest.raises(ValidationError):
        SourceRecord(source_id="../bad", name="Bad", publisher="p", category="x", location="x")
    (tmp_path / "example.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        registry.get("example")


def test_permissions_fail_closed() -> None:
    source = example()
    assert not check_usage(source, UsageRequest()).allowed
    assert check_usage(source, UsageRequest(attribution_provided=True, commercial=True)).allowed
    assert not check_usage(
        source, UsageRequest(attribution_provided=True, redistribution=True)
    ).allowed
    assert not check_usage(
        source, UsageRequest(attribution_provided=True, derivatives=True)
    ).allowed
    source.licence = LicenceTerms()
    assert not check_usage(source, UsageRequest()).allowed
    with pytest.raises(ValidationError):
        LicenceTerms(attribution="restricted")
    with pytest.raises(ValidationError):
        UsageRequest.model_validate({"attribution_provided": "yes"})


class OfflineConnector(Connector):
    @property
    def info(self) -> ConnectorInfo:
        return ConnectorInfo(
            connector_id="fixture",
            version="1",
            categories=["roads"],
            formats=["json"],
            output_metadata=["source"],
            propagates_licence=True,
            propagates_attribution=True,
            bounded_execution=True,
            cancellation=True,
        )

    def describe_offline(self, query: ConnectorQuery) -> ConnectorResult:
        return ConnectorResult(source=query.source, metadata={"mode": "offline"})


def test_connector_contract_preserves_source() -> None:
    connector = OfflineConnector()
    source = example()
    result = connector.describe_offline(ConnectorQuery(source=source, deadline_seconds=1))
    assert result.source == source
    assert connector.info.network is False
    with pytest.raises(ValidationError):
        ConnectorQuery(source=source, deadline_seconds=0)


def test_project_source_snapshot(tmp_path: Path) -> None:
    source = example()
    project = complete()
    project.source_ids = [source.source_id]
    folder = create_project(tmp_path, project)
    from geoproduct.project import open_project

    assert open_project(folder).source_ids == ["example"]
    target = associate_source(folder, source)
    assert parse_source(json.loads(target.read_text(encoding="utf-8"))) == source
    source.name = "Changed"
    assert parse_source(json.loads(target.read_text(encoding="utf-8"))).name == "Example"
    with pytest.raises(FileExistsError):
        associate_source(folder, source)


def test_cli_registry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "input.json"
    path.write_bytes(encode_source(example()))
    args = ["--workspace", str(tmp_path), "source"]
    assert main([*args, "register", str(path)]) == 0
    capsys.readouterr()
    assert main([*args, "show", "example"]) == 0
    assert json.loads(capsys.readouterr().out)["source_id"] == "example"
    assert main([*args, "list"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1
    assert main([*args, "validate", "example"]) == 1
    capsys.readouterr()
    assert main([*args, "validate", "example", "--usage", '{"attribution_provided":true}']) == 0
    capsys.readouterr()
    assert main([*args, "register", str(path)]) == 1
    capsys.readouterr()
    folder = create_project(tmp_path / "projects", complete())
    assert main([*args, "associate", folder.name, "example"]) == 0
    capsys.readouterr()
    snapshot = folder / "metadata" / "sources" / "example.json"
    assert parse_source(json.loads(snapshot.read_text(encoding="utf-8"))) == example()
    assert main([*args, "associate", folder.name, "example"]) == 1


def test_failed_install_preserves_existing_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import geoproduct.source_registry as module

    registry = SourceRegistry(tmp_path)
    target = tmp_path / "example.json"
    target.write_bytes(b"existing")

    def fail(_source: object, _target: object) -> None:
        raise OSError("injected install failure")

    monkeypatch.setattr(module.os, "link", fail)
    with pytest.raises(OSError, match="injected install failure"):
        registry.register(example())
    assert target.read_bytes() == b"existing"
    assert list(tmp_path.iterdir()) == [target]
