"""The app must say on screen WHY it is not on the real market, and never signal on unintended demo data."""
from app.config import Settings
from app.core.cache import Store
from app.data.adapters.mock import MockHistory
from app.workers.engine_runner import EngineRunner


def _r(**kw):
    return EngineRunner(Settings(_env_file=None, **kw), Store(""))


def test_reasons():
    assert "FEEDS=[\"mock\"]" in _r(feeds=["mock"]).demo_reason()
    assert not _r(feeds=["mock"]).demo_unintended()                         # deliberate demo: allowed
    r = _r(feeds=["twelvedata_bars"], twelvedata_api_key="")
    assert "TWELVEDATA_API_KEY is missing" in r.demo_reason() and r.demo_unintended()
    assert "Not live" in r._data_block(0)                                    # no signals on it
    ok = _r(feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32)
    assert ok.demo_reason() is None
    ok.history = MockHistory(ok._mock(), days=60)                            # provider failed → demo history
    assert "rejected the key" in ok.demo_reason()


def test_missing_key_falls_back_visibly_instead_of_crashing():
    r = _r(feeds=["twelvedata_bars"], twelvedata_api_key="")
    assert [s.name for s in r._build_sources()] == ["mock"]


def test_two_touch_level_is_listed_as_pending_never_a_zone_or_setup():
    from app.engine.entities import TF
    from app.engine.structure import atr_series, read_structure
    from app.engine.zones import mark_zones, pending_levels
    from tests.fixtures import path_candles
    cs = path_candles([4060, 4000, 4050, 4001, 4080], 8)                   # support touched only twice
    st = read_structure(cs)
    a = atr_series(cs)
    assert not [z for z in mark_zones(cs, TF.H4, a, st.pivots) if z.bottom - 3 <= 4000 <= z.top + 3]
    lv = [x for x in pending_levels(cs, TF.H4, a, st.pivots) if x["bottom"] - 3 <= 4000 <= x["top"] + 3]
    assert lv and lv[0]["touches"] == 2 and lv[0]["kind"] == "SUPPORT"
