import hashlib
import importlib.util
from pathlib import Path

import pytest

def test_geo_bootstrap_cold_and_preserve(tmp_path, monkeypatch):
    path = Path(__file__).parents[1] / "src/lamtools_core/plugins/bundled/network-exploration/engine_install.py"
    spec = importlib.util.spec_from_file_location("easynet_geo_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assets = {"Country.mmdb": ("country.mmdb", 1, 4, hashlib.sha256(b"good").hexdigest()),
              "GeoSite.dat": ("geosite.dat", 2, 4, hashlib.sha256(b"data").hexdigest())}
    monkeypatch.setattr(module, "GEO_ASSETS", assets)
    bundle = tmp_path / "app"
    source = bundle / "resources" / "geo"
    source.mkdir(parents=True)
    for name, content in [("Country.mmdb", b"good"), ("GeoSite.dat", b"data"),
                          ("LICENSE.txt", b"license"), ("NOTICE.txt", b"notice")]:
        (source / name).write_bytes(content)
    profile = tmp_path / "qa"
    module._ensure_runtime_geo(bundle, profile)
    old = profile / "runtime" / "Country.mmdb"
    other = profile / "runtime" / "GeoSite.dat"
    assert old.read_bytes() == b"good"
    old.write_bytes(b"old release")
    other.unlink()
    module._ensure_runtime_geo(bundle, profile, True)
    assert old.read_bytes() == b"old release" and other.read_bytes() == b"data"
    module._ensure_runtime_geo(bundle, profile)
    assert old.read_bytes() == b"good"
    (source / "GeoSite.dat").write_bytes(b"bad!")
    with pytest.raises(ValueError, match="GeoSite.dat"):
        module._ensure_runtime_geo(bundle, tmp_path / "bad-profile")
    assert not (tmp_path / "bad-profile").exists()
