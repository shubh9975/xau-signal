"""Rule Z6: multi-timeframe "shell" nesting (Daily → 4H → 1H → 30m → 15m → 5m)."""
from __future__ import annotations

from .params import DEFAULT_PARAMS, EngineParams
from .entities import SHELL_ORDER, TF, Zone


def _inside_frac(child: Zone, parent: Zone) -> float:
    inter = min(child.top, parent.top) - max(child.bottom, parent.bottom)
    if inter <= 0:
        return 0.0
    return inter / max(child.width, 1e-9)


def nest(zones_by_tf: dict[TF, list[Zone]], p: EngineParams = DEFAULT_PARAMS) -> None:
    """Link each zone to the best containing zone on the nearest higher TF that has one.

    Mutates nest_depth / parent_id / strength. Idempotent: strength is always
    recomputed from base_strength, so repeated runs never compound.
    """
    order = [tf for tf in SHELL_ORDER if tf in zones_by_tf]
    for i, tf in enumerate(order):
        for z in zones_by_tf[tf]:
            z.nest_depth, z.parent_id = 1, None
            for higher in reversed(order[:i]):          # nearest higher TF first
                best, best_f = None, 0.0
                for pz in zones_by_tf[higher]:
                    f = _inside_frac(z, pz)
                    if f > best_f:
                        best, best_f = pz, f
                if best is not None and best_f >= p.nest_overlap:
                    z.parent_id = best.id
                    z.nest_depth = best.nest_depth + 1
                    break
            z.strength = min(100.0, z.base_strength + 10.0 * (z.nest_depth - 1))


def refine(zone: Zone, zones_by_tf: dict[TF, list[Zone]], refine_tfs: tuple[TF, ...], min_touches: int = 3) -> Zone:
    """Walk down the shells from `zone` and return the innermost nested child (Z6). A refined zone must pass
    the same 3-touch check as any tradable zone; otherwise the parent is kept."""
    current = zone
    for tf in refine_tfs:
        children = [z for z in zones_by_tf.get(tf, [])
                    if z.parent_id == current.id and z.state.value != "RETIRED" and len(z.touches) >= min_touches]
        if not children:
            children = [z for z in zones_by_tf.get(tf, []) if _inside_frac(z, current) >= 0.5
                        and z.state.value != "RETIRED" and len(z.touches) >= min_touches]
        if children:
            current = max(children, key=lambda z: (z.strength, len(z.touches)))
    return current
