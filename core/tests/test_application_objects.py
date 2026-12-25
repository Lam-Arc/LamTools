from lamtools_core.computer_use import application_objects as app


def test_explicit_members_only_and_stable_lease_refs(monkeypatch):
    monkeypatch.setattr(app, "_aumid", lambda hwnd, pid: "app.synthetic" if hwnd != 30 else "app.other")
    def no_exe(*args):
        raise AssertionError("AUMID has priority")
    monkeypatch.setattr(app, "_process_image", no_exe)
    objects = app.ApplicationObjects()
    ref = objects.describe(10, 101, 1, "window1")
    assert ref == objects.describe(20, 202, 2, "window2")
    other = objects.describe(30, 101, 1, "window3")
    assert ref != other and ref.startswith("app-") and "synthetic" not in ref
    assert objects.windows(ref) == ("window1", "window2")
    assert objects.windows(other) == ("window3",)
    objects.forget("window1")
    assert objects.windows(ref) == ("window2",)
    objects.forget("window2")
    assert objects.windows(ref) == ()
    assert objects.describe(20, 202, 2, "window4") == ref
    objects.clear()
    assert objects.windows(ref) == ()
    assert objects.describe(20, 202, 2, "window4") != ref


def test_exe_full_path_and_process_instance_fallback(monkeypatch):
    monkeypatch.setattr(app, "_aumid", lambda *args: "")
    paths = {1: r"C:\Program Files\Synthetic\app.exe", 2: r"c:\PROGRAM FILES\synthetic\APP.EXE",
             3: r"D:\Program Files\Synthetic\app.exe"}
    monkeypatch.setattr(app, "_process_image", lambda pid, _: app._normalize_image(paths.get(pid, "")))
    objects = app.ApplicationObjects()
    a = objects.describe(10, 1, 10, "w1")
    assert a == objects.describe(20, 2, 20, "w2")
    assert a != objects.describe(30, 3, 30, "w3")
    process = objects.describe(40, 4, 40, "w4")
    assert process == objects.describe(50, 4, 40, "w5")
    assert process != objects.describe(60, 4, 41, "w6")
    assert objects.windows("unknown") == ()


def test_lexical_image_normalization_does_not_reach_files():
    assert app._normalize_image(r"C:\Programs\Foo\..\Bar.EXE") == r"c:\programs\bar.exe"
    assert app._normalize_image(r"\\?\C:\Programs\Bar.EXE") == r"c:\programs\bar.exe"
    assert app._normalize_image(r"\\?\UNC\server\share\app.exe") == r"\\server\share\app.exe"
    assert app._normalize_image("app.exe") == ""
