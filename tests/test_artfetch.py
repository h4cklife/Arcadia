import arcadia.ui.artfetch as af
from arcadia.ui.artfetch import ArtFetchJob, FetchEvent, cover_url


def test_cover_url_fuzzy_and_exact():
    idx = {"super mario bros": "Super Mario Bros. (World).png"}
    u = cover_url("nes", "Super Mario Bros.", idx)
    assert u and "Super%20Mario%20Bros." in u
    assert cover_url("nes", "Nope", idx) is None        # no fuzzy match
    assert cover_url("nes", "Foo", None).endswith("Foo.png")   # exact mode


def test_job_runs_target_on_thread_and_reports():
    job = ArtFetchJob()

    def target(j, x):
        j.emit(FetchEvent(type="done", message=f"ok {x}"))

    assert job.start(target, 7)
    job._thread.join(2)
    assert any(e.message == "ok 7" for e in job.poll())


def test_job_error_is_reported():
    job = ArtFetchJob()

    def boom(j):
        raise RuntimeError("kaboom")

    job.start(boom)
    job._thread.join(2)
    evs = job.poll()
    assert any(e.type == "error" and "kaboom" in e.message for e in evs)


def test_run_cover_fetch_emits_file_events(cfg, monkeypatch):
    nes = cfg.roms_dir / "nes"
    nes.mkdir()
    (nes / "Metroid.nes").write_bytes(b"\x00")
    (nes / "Zelda.nes").write_bytes(b"\x00")
    monkeypatch.setattr(af, "boxart_index",
                        lambda c: {"metroid": "Metroid (USA).png",
                                   "zelda": "Zelda (USA).png"})

    def fake_dl(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"img")
        return True

    monkeypatch.setattr(af, "download", fake_dl)
    job = ArtFetchJob()
    af.run_cover_fetch(job, cfg, "nes")

    evs = job.poll()
    files = [e for e in evs if e.type == "file"]
    assert {e.item_id for e in files} == {"rom:nes:Metroid", "rom:nes:Zelda"}
    assert all(e.path.endswith(".png") for e in files)
    done = [e for e in evs if e.type == "done"][-1]
    assert done.downloaded == 2 and done.missed == 0


def test_run_cover_fetch_respects_cancel(cfg, monkeypatch):
    nes = cfg.roms_dir / "nes"
    nes.mkdir()
    for n in ("A", "B", "C"):
        (nes / f"{n}.nes").write_bytes(b"\x00")
    monkeypatch.setattr(af, "boxart_index", lambda c: None)
    monkeypatch.setattr(af, "download", lambda u, d: False)

    job = ArtFetchJob()
    job.cancel()
    af.run_cover_fetch(job, cfg, "nes")
    done = [e for e in job.poll() if e.type == "done"][-1]
    assert done.message == "cancelled"


def test_run_cover_fetch_limit(cfg, monkeypatch):
    nes = cfg.roms_dir / "nes"
    nes.mkdir()
    for n in ("A", "B", "C", "D"):
        (nes / f"{n}.nes").write_bytes(b"\x00")
    monkeypatch.setattr(af, "boxart_index", lambda c: None)

    def fake_dl(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"img")
        return True

    monkeypatch.setattr(af, "download", fake_dl)
    job = ArtFetchJob()
    af.run_cover_fetch(job, cfg, "nes", limit=2)
    done = [e for e in job.poll() if e.type == "done"][-1]
    assert done.downloaded == 2
