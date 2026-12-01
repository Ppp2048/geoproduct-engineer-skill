"""Stored stage data: a preview reads only the first items of a large output (audit GP-09)."""

import json
from pathlib import Path

import pytest

import geoproduct.workspace as workspace_module
from geoproduct.engine import data as stage_data
from geoproduct.engine.data import BuildingSet, DataKind, RecordSet
from geoproduct.errors import GeoProductError
from geoproduct.providers.base import BuildingFootprint
from geoproduct.schemas import ErrorCode, Evidence, Record, Source, SourceType

SOURCE = Source(id="src_test", title="Test list", type=SourceType.user_file, url_or_ref="file:x")


def record_set(count: int) -> RecordSet:
    """Records with non-ASCII names, so a small read can cut a character in half."""
    records, evidence = [], []
    for i in range(count):
        ev = Evidence(id=f"ev_{i}", source_id=SOURCE.id, supports=["name"])
        records.append(
            Record.model_validate(
                {"id": f"r-{i}", "name": f"Café Ångström {i}", "evidence_ids": [ev.id]}
            )
        )
        evidence.append(ev)
    return RecordSet(records=records, sources=[SOURCE], evidence=evidence)


def building_set(count: int) -> BuildingSet:
    buildings = []
    for i in range(count):
        x = 0.001 * i
        ring = [[x, 0.0], [x + 0.0005, 0.0], [x + 0.0005, 0.0005], [x, 0.0005], [x, 0.0]]
        buildings.append(
            BuildingFootprint.model_validate(
                {
                    "ref": {"provider": "fixture", "id": f"b-{i}"},
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "name": f"Häuser {i}",
                    "levels": 2,
                }
            )
        )
    return BuildingSet(buildings=buildings, sources=[SOURCE])


@pytest.mark.parametrize("chunk", [1, 7, 64 * 1024])
@pytest.mark.parametrize("limit", [0, 1, 5, 40])
def test_the_head_is_the_first_items_of_the_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunk: int, limit: int
) -> None:
    monkeypatch.setattr(stage_data, "READ_CHUNK", chunk)
    stage_data.save(record_set(12), tmp_path / "records")
    stage_data.save(building_set(12), tmp_path / "buildings")

    whole = stage_data.load(DataKind.records, tmp_path / "records")
    head = stage_data.head(DataKind.records, tmp_path / "records", limit)
    assert isinstance(whole, RecordSet)
    assert isinstance(head.data, RecordSet)
    assert head.data.records == whole.records[:limit]
    assert head.validation == "partial"
    assert head.inspected == min(limit, 12)

    whole_b = stage_data.load(DataKind.buildings, tmp_path / "buildings")
    head_b = stage_data.head(DataKind.buildings, tmp_path / "buildings", limit)
    assert isinstance(whole_b, BuildingSet)
    assert isinstance(head_b.data, BuildingSet)
    assert head_b.data.buildings == whole_b.buildings[:limit]
    assert head_b.inspected == min(limit, 12)


def test_the_head_does_not_read_the_whole_file(tmp_path: Path) -> None:
    """Audit GP-09: a preview loaded the whole output. The file is cut off half-way, so
    loading it fails, but its first items are still read."""
    folder = tmp_path / "records"
    stage_data.save(record_set(5000), folder)
    path = folder / "records.geojson"
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    head = stage_data.head(DataKind.records, folder, 5)
    assert isinstance(head.data, RecordSet)
    assert [r.id for r in head.data.records] == ["r-0", "r-1", "r-2", "r-3", "r-4"]
    with pytest.raises(GeoProductError) as caught:
        stage_data.load(DataKind.records, folder)
    assert caught.value.code == ErrorCode.internal


@pytest.mark.parametrize("reader", ["load", "head"])
def test_invalid_persisted_record_is_detected(tmp_path: Path, reader: str) -> None:
    folder = tmp_path / "records"
    data = RecordSet(
        records=[
            Record.model_validate(
                {"id": "bad", "geometry": {"type": "Point", "coordinates": [181, 0]}}
            )
        ]
    )
    with pytest.raises(GeoProductError, match=r"bad.*invalid geometry"):
        stage_data.save(data, folder)
    assert not folder.exists()
    stage_data.save(record_set(1), folder)
    path = folder / "records.geojson"
    content = json.loads(path.read_text(encoding="utf-8"))
    content["features"][0]["id"] = "bad"
    content["features"][0]["geometry"] = {"type": "Point", "coordinates": [181, 0]}
    path.write_text(json.dumps(content), encoding="utf-8")
    read = (
        (lambda: stage_data.load(DataKind.records, folder))
        if reader == "load"
        else (lambda: stage_data.head(DataKind.records, folder, 5))
    )
    with pytest.raises(GeoProductError) as caught:
        read()
    assert "bad" in str(caught.value)
    assert "geometry" in str(caught.value).lower()


def test_invalid_persisted_building_is_detected(tmp_path: Path) -> None:
    folder = tmp_path / "buildings"
    data = building_set(1)
    bad = {"type": "Polygon", "coordinates": [[[181, 0], [181, 1], [180, 0], [181, 0]]]}
    data.buildings[0] = BuildingFootprint.model_validate(
        {**data.buildings[0].model_dump(), "geometry": bad}
    )
    with pytest.raises(GeoProductError, match=r"fixture:b-0.*invalid geometry"):
        stage_data.save(data, folder)
    assert not folder.exists()
    stage_data.save(building_set(1), folder)
    path = folder / "buildings.geojson"
    content = json.loads(path.read_text(encoding="utf-8"))
    content["features"][0]["id"] = "bad"
    content["features"][0]["geometry"] = bad
    path.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(GeoProductError, match=r"bad.*invalid geometry"):
        stage_data.load(DataKind.buildings, folder)


def test_direct_building_feature_rejects_copied_invalid_geometry() -> None:
    building = (
        building_set(1)
        .buildings[0]
        .model_copy(
            update={
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [181, 1], [0, 0]]]}
            }
        )
    )
    with pytest.raises(ValueError, match=r"fixture:b-0.*invalid geometry"):
        stage_data.building_feature(building)


def test_failed_save_preserves_existing_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "records"
    stage_data.save(record_set(1), folder)
    original = {path.name: path.read_bytes() for path in folder.iterdir()}
    replace = workspace_module._transaction_replace
    calls = 0

    def fail_second_file(source: Path, target: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 4:
            raise OSError("injected provenance failure")
        replace(source, target)

    monkeypatch.setattr(workspace_module, "_transaction_replace", fail_second_file)
    with pytest.raises(OSError, match="injected provenance failure"):
        stage_data.save(record_set(2), folder)
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == original


def test_a_head_beyond_a_cut_off_end_is_unreadable(tmp_path: Path) -> None:
    folder = tmp_path / "records"
    stage_data.save(record_set(3), folder)
    path = folder / "records.geojson"
    path.write_bytes(path.read_bytes()[:-30])
    with pytest.raises(GeoProductError) as caught:
        stage_data.head(DataKind.records, folder, 5)
    assert caught.value.code == ErrorCode.internal


def test_a_file_laid_out_otherwise_is_loaded_whole(tmp_path: Path) -> None:
    folder = tmp_path / "records"
    stage_data.save(record_set(3), folder)
    path = folder / "records.geojson"
    path.write_text(json.dumps(json.loads(path.read_text("utf-8")), indent=2), "utf-8")
    head = stage_data.head(DataKind.records, folder, 2)
    assert isinstance(head.data, RecordSet)
    assert [r.id for r in head.data.records] == ["r-0", "r-1"]
    assert head.inspected == 3
    assert head.validation == "partial"


@pytest.mark.parametrize(("count", "limit"), [(0, 0), (0, 5), (1, 5), (3, 1)])
def test_preview_is_explicitly_partial_even_if_all_items_fit(
    tmp_path: Path, count: int, limit: int
) -> None:
    stage_data.save(record_set(count), tmp_path)
    result = stage_data.head(DataKind.records, tmp_path, limit)
    assert isinstance(result, stage_data.StagePreview)
    assert result.validation == "partial"
    assert result.inspected == min(count, limit)
    assert stage_data.kind_of(result) is None
    assert isinstance(stage_data.load(DataKind.records, tmp_path), RecordSet)
    rejected = tmp_path / "not-a-dataset"
    with pytest.raises(TypeError, match="not stage data: StagePreview"):
        stage_data.save(result, rejected)  # type: ignore[arg-type]
    assert not rejected.exists()
