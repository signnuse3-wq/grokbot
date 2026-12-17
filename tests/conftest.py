"""Isolate pytest runs from local .env and production data/events.jsonl and data/trading_state.json."""
import os
import pytest

# Prevent a developer's local .env from overriding Config defaults during pytest collection.
os.environ.setdefault("CROKBOT_DISABLE_DOTENV", "1")


@pytest.fixture(autouse=True)
def _isolate_desk_persistence_paths(tmp_path, monkeypatch):
    import crokbot.config as cfg_mod

    test_events = str(tmp_path / "test_events.jsonl")
    test_state = str(tmp_path / "test_trading_state.json")
    monkeypatch.setitem(cfg_mod.Config.model_fields["events_path"]._attributes_set, "default", test_events)
    monkeypatch.setitem(cfg_mod.Config.model_fields["state_path"]._attributes_set, "default", test_state)
    cfg_mod.Config.model_fields["events_path"].default = test_events
    cfg_mod.Config.model_fields["state_path"].default = test_state
    cfg_mod.Config.model_rebuild(force=True)
    cfg_mod.config.events_path = test_events
    cfg_mod.config.state_path = test_state
