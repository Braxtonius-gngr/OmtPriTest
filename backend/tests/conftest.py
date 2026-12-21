import pytest

from backend import writerprompts as _wp


@pytest.fixture(autouse=True)
def _writer_prompts_isolated(tmp_path_factory, monkeypatch):
    """Every test reads and writes its own writer-prompts file, never the live one in /mnt/models/omt/data."""
    monkeypatch.setattr(_wp, "DATA_PATH", str(tmp_path_factory.mktemp("wp") / "writer_prompts.json"))
    _wp.set_settings(rw_mzqv_rule=True, rw_budget=True)   # older tests expect these rules on; the switch tests reset them
    _wp._CACHE.update(key=None, data=None)
    yield
