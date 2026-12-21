"""The accepted turn, not inspection or a rejected send, fixes the session mode."""
from lamtools_core.app.live.turn_options import _select_turn_active_mode


def select(mode=None, *, accepted=None, metadata=None):
    return _select_turn_active_mode(
        params={} if mode is None else {"active_mode": mode},
        session_metadata=metadata or {},
        accepted_mode=accepted,
    )


def test_preparing_an_unsent_mode_has_no_effect_on_the_next_attempt():
    params, chosen = select("auto")
    assert (params["active_mode"], chosen) == ("auto", "auto")
    params, chosen = select("chat")
    assert (params["active_mode"], chosen) == ("chat", "chat")


def test_fallback_for_a_new_session_is_work():
    params, chosen = select()
    assert (params["active_mode"], chosen) == ("work", "work")


def test_first_accepted_mode_wins_over_subsequent_composer_choices():
    params, chosen = select("auto", accepted="chat")
    assert (params["active_mode"], chosen) == ("chat", "chat")


def test_legacy_modes_used_by_accepted_turns_still_read_correctly():
    assert select("auto", accepted="consider")[1] == "chat"
    assert select("auto", accepted="execute")[1] == "work"


def test_auxiliary_sessions_keep_server_side_constraints():
    params, chosen = select("work", metadata={"ui_surface": "auxiliary"})
    assert params["active_mode"] == "work"
    assert chosen is None
