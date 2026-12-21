from pathlib import Path
from subprocess import CompletedProcess

from lamtools_core.library import office


def test_office_editor_opens_original_outside_windows_job(tmp_path, monkeypatch):
    source = tmp_path / "中文表格.xlsx"
    engine = tmp_path / "soffice.com"
    calls = []
    monkeypatch.setattr(office, "_find_office", lambda: engine)
    monkeypatch.setattr(office.os, "name", "nt")
    monkeypatch.setattr(office.subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000, raising=False)
    monkeypatch.setattr(office.subprocess, "Popen", lambda args, **kwargs: calls.append((args, kwargs)))

    assert office.open_office_editor(source)
    args, options = calls[0]
    assert args == [str(engine.with_suffix(".exe")), str(source)]
    assert options["creationflags"] == 0x01000000


def test_office_preview_caches_current_revision_and_keeps_source(tmp_path, monkeypatch):
    source = tmp_path / "中文表格.xls"
    source.write_bytes(b"original")
    calls = []
    monkeypatch.setattr(office, "_find_office", lambda: Path("soffice.com"))

    def convert(args, **kwargs):
        calls.append(args)
        out = Path(args[args.index("--outdir") + 1])
        assert args[-1] == str(source)
        (out / "中文表格.pdf").write_bytes(b"%PDF-1.7\nconverted")
        return CompletedProcess(args, 0)

    monkeypatch.setattr(office.subprocess, "run", convert)
    engine = office.OfficePreview()
    first = engine.prepare(source)
    assert engine.prepare(source) == first
    assert engine.pdf(first["id"]).read_bytes().startswith(b"%PDF-")
    assert len(calls) == 1
    assert source.read_bytes() == b"original"
    source.write_bytes(b"new revision")
    assert engine.prepare(source)["id"] != first["id"]
    assert len(calls) == 2
