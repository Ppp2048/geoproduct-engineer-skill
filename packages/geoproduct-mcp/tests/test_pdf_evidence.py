"""Offline PDF fixtures, actual worker IPC and evidence persistence."""

import io
import json
import sys
from hashlib import sha256
from pathlib import Path

import httpx2
import pytest

from geoproduct.errors import GeoProductError
from geoproduct.fetch import MAX_FETCH_BYTES, Fetcher
from geoproduct.schemas import ErrorCode, Evidence, ExcerptCheck, SourceType
from geoproduct_mcp.tools import records, sources
from geoproduct_mcp.tools.common import Job, ServerState


def document(*, encrypted: bool = False, image_only: bool = False) -> bytes:
    pdf = pytest.importorskip("pypdf", reason="requires pdf extra")
    g = pdf.generic
    writer = pdf.PdfWriter()
    for data in (
        [b"q 20 0 0 20 10 10 cm BI /W 1 /H 1 /BPC 8 /CS /RGB ID \xff\x00\x00 EI Q"]
        if image_only
        else [
            b"BT /F1 12 Tf 40 720 Td (Synthetic report) Tj ET",
            b"BT /F1 12 Tf 40 720 Td (Sample Clinic) Tj "
            b"0 -20 Td (Site    Beds) Tj 0 -20 Td (North    12) Tj ET",
        ]
    ):
        page = writer.add_blank_page(width=612, height=792)
        font = g.DictionaryObject(
            {
                g.NameObject("/Type"): g.NameObject("/Font"),
                g.NameObject("/Subtype"): g.NameObject("/Type1"),
                g.NameObject("/BaseFont"): g.NameObject("/Helvetica"),
            }
        )
        page[g.NameObject("/Resources")] = g.DictionaryObject(
            {g.NameObject("/Font"): g.DictionaryObject({g.NameObject("/F1"): font})}
        )
        stream = g.DecodedStreamObject()
        stream.set_data(data)
        page[g.NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("test")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def register(state: ServerState, path: Path) -> str:
    done = sources.register_source(
        state, title="Synthetic", type=SourceType.document, url_or_ref=str(path)
    )
    return str(done.output.model_dump()["source"]["id"])


def check(state: ServerState, source_id: str, text: str) -> Evidence:
    item = Evidence(
        id="ev",
        source_id=source_id,
        supports=["name"],
        excerpt=text,
        excerpt_page=99,
        excerpt_check=ExcerptCheck.verified,
        locator="manual",
    )
    return sources.check_excerpts(state, [item])[0]


def test_pdf_evidence_and_refresh(state: ServerState, job: Job) -> None:
    path = state.workspace.path("sample.pdf")
    raw = document()
    path.write_bytes(raw)
    sid = register(state, path)
    result = sources.fetch_source_data(state, job, source_id=sid).output.model_dump()
    folder = state.sources.folder(sid)
    meta = json.loads((folder / "fetch.json").read_text())
    assert result["sha256"] == sha256(raw).hexdigest() == meta["sha256"]
    assert (folder / "content.pdf").read_bytes() == raw
    assert result["extractor"] == "pypdf"
    assert result["extractor_version"] == meta["pdf"]["version"]
    assert result["page_count"] == 2
    assert meta["pdf"]["tables"] == [{"page": 2, "rows": [["Site", "Beds"], ["North", "12"]]}]
    found = check(state, sid, "sample   CLINIC")
    assert found.excerpt_check == ExcerptCheck.verified
    assert found.excerpt_page == 2
    assert found.locator == "manual"
    dataset = records.create_dataset(
        state,
        job,
        records=[{"id": "sample", "name": "Sample Clinic", "evidence_ids": ["ev"]}],
        evidence=[found],
    )
    assert "ev: PDF page 2" in dataset.summary
    saved = state.datasets.load(dataset.output.model_dump()["dataset"]["dataset_id"])
    assert saved.evidence[0].excerpt_page == 2
    assert check(state, sid, "North 12").excerpt_page == 2
    for text in ("invented", "report Sample"):
        missing = check(state, sid, text)
        assert missing.excerpt_check == ExcerptCheck.not_found
        assert missing.excerpt_page is None
    path.write_bytes(b"%PDF-1.7 invalid")
    with pytest.raises(GeoProductError) as error:
        sources.fetch_source_data(state, job, source_id=sid)
    assert error.value.code == ErrorCode.invalid_input
    assert check(state, sid, "Sample Clinic").excerpt_page == 2
    (folder / "content.pdf").write_bytes(b"changed")
    assert check(state, sid, "Sample Clinic").excerpt_check == ExcerptCheck.not_checked
    (folder / "content.pdf").write_bytes(raw)
    (folder / "text.txt").write_text("fabricated")
    assert check(state, sid, "fabricated").excerpt_check == ExcerptCheck.not_checked
    path.write_bytes(document(image_only=True))
    result = sources.fetch_source_data(state, job, source_id=sid).output.model_dump()
    assert result["text_chars"] is None
    unchecked = check(state, sid, "Sample Clinic")
    assert unchecked.excerpt_check == ExcerptCheck.not_checked
    assert unchecked.excerpt_reason == "no_extractable_text"
    assert unchecked.excerpt_page is None
    assert not (folder / "text.txt").read_bytes()


def test_remote_pdf_and_encryption() -> None:
    body = document()

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/robots.txt":
            return httpx2.Response(404)
        return httpx2.Response(200, content=body, headers={"content-type": "application/pdf"})

    fetcher = Fetcher("test", transport=httpx2.MockTransport(respond))
    result = fetcher.fetch("https://example.org/report")
    assert result.pdf is not None
    assert result.pdf.pages == 2
    body = document(encrypted=True)
    with pytest.raises(GeoProductError, match="Encrypted"):
        fetcher.fetch("https://example.org/report")


def test_local_pdf_limits_and_cancellation(state: ServerState, job: Job) -> None:
    path = state.workspace.path("large.pdf")
    with path.open("wb") as stream:
        stream.truncate(MAX_FETCH_BYTES + 1)
    sid = register(state, path)
    with pytest.raises(GeoProductError) as err:
        sources.fetch_source_data(state, job, source_id=sid)
    assert err.value.code == ErrorCode.too_large
    with pytest.raises(GeoProductError) as err:
        Fetcher("test", timeout_s=1e-12).read_pdf(path)
    assert err.value.code == ErrorCode.timeout
    with pytest.raises(GeoProductError) as err:
        Fetcher("test").read_pdf(path, cancelled=lambda: True)
    assert err.value.code == ErrorCode.cancelled
    assert not (state.sources.folder(sid) / "content.pdf").exists()


def test_missing_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    from geoproduct.pdf_evidence import extract_pdf

    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(GeoProductError, match="pdf extra") as err:
        extract_pdf(b"%PDF-1.7")
    assert err.value.code == ErrorCode.provider_unavailable


def test_pdf_extraction_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    from geoproduct import pdf_evidence

    body = document()
    for bound in ("MAX_PAGES", "MAX_TEXT", "MAX_ROWS"):
        with monkeypatch.context() as patch:
            patch.setattr(pdf_evidence, bound, 1)
            with pytest.raises(GeoProductError) as error:
                pdf_evidence.extract_pdf(body)
            assert error.value.code == ErrorCode.too_large


def test_pdf_file_outside_workspace(state: ServerState, job: Job, tmp_path: Path) -> None:
    path = tmp_path / "outside.pdf"
    path.write_bytes(b"untrusted")
    sid = register(state, path)
    with pytest.raises(GeoProductError) as error:
        sources.fetch_source_data(state, job, source_id=sid)
    assert error.value.code == ErrorCode.path_not_allowed


def test_recheck_after_valid_replacement(state: ServerState, job: Job) -> None:
    path = state.workspace.path("report.pdf")
    original = document()
    path.write_bytes(original)
    sid = register(state, path)
    sources.fetch_source_data(state, job, source_id=sid)
    previous = check(state, sid, "Sample Clinic")
    assert previous.excerpt_check == ExcerptCheck.verified
    changed = original.replace(b"Sample Clinic", b"Second Clinic")
    assert changed != original
    path.write_bytes(changed)
    refreshed = sources.fetch_source_data(state, job, source_id=sid).output.model_dump()
    assert refreshed["sha256"] == sha256(changed).hexdigest()
    stale = sources.check_excerpts(state, [previous])[0]
    assert stale.excerpt_check == ExcerptCheck.not_found
    assert stale.excerpt_page is None
    assert check(state, sid, "Second Clinic").excerpt_page == 2
