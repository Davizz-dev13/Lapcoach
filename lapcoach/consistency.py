"""Ritmo repetible por curva en el historial propio, sin usar la vuelta teorica."""
from statistics import median
from hashlib import sha256
from . import core, confidence, routes

MIN_LAPS = 3


def summarize(times):
    out = {'n': len(times)}
    if len(times) < MIN_LAPS:
        return out
    best, typical = min(times), median(times)
    tolerance = max(30, .01 * best)
    hits = sum(t <= best + tolerance for t in times)
    return dict(out, best=round(best, 1), typical=round(typical, 1),
                gap=round(typical-best, 1), tolerance=round(tolerance, 1), hits=hits)


def _signature(lap):
    if not hasattr(lap, '_consistency_sig'):
        lap._consistency_sig = sha256(repr(core.timing_samples(lap)).encode()).digest()
    return lap._consistency_sig


def build(lap, eligible, comparison, corners):
    # Misma combinacion que el panel, con condiciones conocidas iguales.
    candidates = [l for l in eligible if core.lap_key(l) == core.lap_key(lap)
                  and confidence.same_context(l, lap)]
    unique = {_signature(l): l for l in candidates}
    checked = [(l, spans) for l in unique.values()
               for count, spans in [comparison.profile(l)] if count >= 2]
    whole = [l for l, spans in checked if not spans]
    anchor = min(whole, key=lambda l: l.lap_time_ms, default=None)
    # El recorte no puede endurecer el corte de ritmo para las demas vueltas.
    pool = [(core.resample(l)['t_ms'], spans) for l, spans in checked
            if anchor and l.lap_time_ms <= anchor.lap_time_ms * confidence.QUICK]
    zones = []
    for c in corners:
        a, b = c.get('pre', c['start']), c['end']
        times = [ts[b]-ts[a] for ts, spans in pool if ts[b] > ts[a]
                 and not routes.intersects(spans, a/(core.N-1), b/(core.N-1))]
        zones.append(dict(summarize(times), corner=c['n']))
    return {'zones': zones, 'minimum': MIN_LAPS, 'n': len(pool)}
