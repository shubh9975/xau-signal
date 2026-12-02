from app.data.candle_builder import CandleStore, bar_open
from app.data.ticks import Tick
from app.engine.entities import Candle, TF


def test_forming_weekly_keeps_provider_ohlc_after_restart():
    wk = bar_open(1_800_000_000.0, TF.W1)
    cs = CandleStore(tfs=(TF.W1,))
    cs.seed(TF.W1, [Candle(wk - 604800, 3400, 3450, 3380, 3440)])
    cs.seed_forming(TF.W1, Candle(wk, 3441, 3500, 3430, 3490))
    assert cs.forming[TF.W1].o == 3441 and cs.forming[TF.W1].h == 3500 and cs.forming[TF.W1].l == 3430
    cs.on_tick(Tick(wk + 3600.0, 3495.0, 3495.0, 3495.0, "x"))   # live tick extends it, does not reset it
    f = cs.forming[TF.W1]
    assert (f.o, f.h, f.l, f.c) == (3441, 3500, 3430, 3495)
    assert len(cs.closed[TF.W1]) == 1                          # the unfinished week is never a closed bar


def test_seed_forming_ignores_already_closed_bar():
    cs = CandleStore(tfs=(TF.W1,))
    cs.seed(TF.W1, [Candle(1000, 1, 2, 0, 1)])
    cs.seed_forming(TF.W1, Candle(1000, 1, 2, 0, 1))
    assert cs.forming[TF.W1] is None
