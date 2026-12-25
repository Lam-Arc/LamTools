import pytest

from lamtools_core.computer_use.uia import UiaError, _scoped_payload, window_scope


def test_generation_is_host_scoped_not_payload_supplied():
    data, validate = _scoped_payload({"op": "tree", "hwnd": 100, "generation": "fake"})
    assert "generation" not in data
    validate()
    with window_scope(100, "host-window", lambda _: 100):
        data, validate = _scoped_payload({"op": "tree", "hwnd": 100, "generation": "fake"})
        assert data["generation"] == "host-window"
        validate()
        data, validate = _scoped_payload({"op": "value", "ref": "e1"})
        assert data["hwnd"] == 100 and data["generation"] == "host-window"
        validate()
        with pytest.raises(UiaError, match="window_generation_mismatch"):
            _scoped_payload({"op": "invoke", "hwnd": 200, "ref": "e1"})
    assert "generation" not in _scoped_payload({"op": "tree", "hwnd": 100})[0]


def test_validation_rejects_retired_host_generation_even_after_context_created():
    current = {"old-window": 100}
    def resolve(token):
        if token not in current:
            raise ValueError("retired")
        return current[token]
    with window_scope(100, "old-window", resolve):
        data, validate = _scoped_payload({"op": "invoke", "hwnd": 100, "ref": "e1"})
        validate()
        del current["old-window"]
        current["new-window"] = 100
        with pytest.raises(UiaError, match="stale_window_generation"):
            validate()
    with window_scope(100, "new-window", resolve):
        data, validate = _scoped_payload({"op": "tree", "hwnd": 100})
        assert data["generation"] == "new-window"
        validate()
