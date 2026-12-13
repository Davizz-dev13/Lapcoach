"""Comprueba si dos trazadas recorren la misma curva. No lee limites de pista."""
import math
from functools import lru_cache
from . import core


def _route(lap):
    if hasattr(lap, '_route'):
        return lap._route
    out = None
    L = lap.track_len_m
    timed = core.timing_samples(lap)
    if 300 <= L <= 35000 and timed:
        # El dibujo admite huecos mas amplios que una comprobacion de recorte.
        if (timed[0][0]*L <= 18 and (1-timed[-1][0])*L <= 18
                and max((b[0]-a[0])*L for a,b in zip(timed,timed[1:])) <= 32):
            n = max(50, round(L / 7))
            trace = core.recorded_trace(lap, [i/n for i in range(n+1)])
            if trace:
                xy = tuple(zip(trace['x'][:n], trace['y'][:n]))
                raw = [math.dist(xy[i], xy[(i+1) % n]) for i in range(n)]
                if .70*L <= sum(raw) <= 1.35*L and max(raw) <= max(39, L/n*5):
                    out = xy
    lap._route = out
    return out


@lru_cache(maxsize=384)
def _evidence(a, b):
    """Devuelve puntos del recorrido que a acorta respecto a b, o None si no se alinean."""
    n = len(a)
    # Rejilla comun aunque el juego estime una longitud distinta en cada vuelta.
    if len(b) != n:
        old = b
        def pt(i):
            x = i*len(old)/n; j = int(x); f = x-j
            p,q = old[j],old[(j+1)%len(old)]
            return (p[0]+f*(q[0]-p[0]),p[1]+f*(q[1]-p[1]))
        b = tuple(pt(i) for i in range(n))
    def near(i, u, v):
        return min(math.dist(u[i], v[(i+d)%n]) for d in range(-4,5))
    d = [near(i,a,b) for i in range(n)]
    if sum(v <= 8 for v in d) < .75*n:  # distinto origen, variante o posicion no alineada
        return None
    dd = [math.dist(a[i],b[i]) for i in range(n)]
    def acc(xy):
        s = [0.0]
        for i in range(2*n+60):
            s.append(s[-1]+math.dist(xy[i%n],xy[(i+1)%n]))
        return s
    ca, cb = acc(a),acc(b)
    marked = set()
    for i in range(n):
        # Varios puntos consecutivos lejos de la trazada, no un pico aislado.
        if d[i] <= 9 or max(d[(i-1)%n], d[(i+1)%n]) <= 9:
            continue
        # Solo se mide el ahorro de recorrido cuando entrada y salida coinciden.
        k = i+n
        for wa,wb in ((5,5),(8,8),(12,12),(16,16),(20,20),(5,15),(15,5),(10,17),(17,10),(12,22),(22,12)):
            ia, ib = k-wa, k+wb
            if max(dd[ia%n],dd[ib%n]) > 9:
                continue
            la,lb = ca[ib]-ca[ia],cb[ib]-cb[ia]
            if lb-la >= max(10, .085*lb):
                marked.add(i)
                break
    return tuple(sorted(marked))


class Comparison:
    """Un recorte necesita dos trazadas de contraste y mayoria de las comparables."""
    def __init__(self, laps):
        seen = set(); self.items = []; self.checked = {}
        for lap in laps:
            if id(lap) in seen:
                continue
            seen.add(id(lap))
            path = _route(lap)
            if path:
                self.items.append((lap, path))

    def profile(self, lap):
        key = id(lap)
        if key not in self.checked:
            p = _route(lap)
            votes = [0]*len(p) if p else []
            count = 0
            if p:
                same = {(p, lap.lap_time_ms)}
                # Contrastes en distintos puntos del historial, no solo los tiempos mas rapidos.
                pool = [(q, xy) for q,xy in self.items if q is not lap and core.track_key(q) == core.track_key(lap)]
                if len(pool) > 16:
                    pool = [pool[round(k*(len(pool)-1)/15)] for k in range(16)]
                for q,xy in pool:
                    sig = (xy, q.lap_time_ms)
                    if sig in same:
                        continue
                    same.add(sig)
                    marked = _evidence(p,xy)
                    if marked is not None:
                        count += 1
                        for i in marked:
                            votes[i] += 1
            spans = []
            for i,v in enumerate(votes):
                if v < 2 or 2*v <= count:
                    continue
                a,b = max(0,(i-.6)/len(p)),min(1,(i+.6)/len(p))
                if spans and a <= spans[-1][1]:
                    spans[-1] = (spans[-1][0], b)
                else:
                    spans.append((a,b))
            if votes and votes[0] >= 2 and 2*votes[0] > count:
                if spans[-1][1] >= 1-.6/len(p):
                    spans[-1] = (spans[-1][0], 1)
                else:
                    spans.append((1-.6/len(p),1))
            self.checked[key] = (count, spans)
        return self.checked[key]

    def spans(self, lap):
        if hasattr(lap, '_ideal_unmatched'):
            return lap._ideal_unmatched
        return self.profile(lap)[1]

    def corners(self, ref):
        if self.spans(ref):
            candidates = [l for l,_ in self.items if l is not ref and core.track_key(l) == core.track_key(ref)
                          and _evidence(_route(ref), _route(l)) is not None and not self.spans(l)]
            if candidates:
                return core.reference_corners(min(candidates, key=lambda l:l.lap_time_ms))
        return core.reference_corners(ref)

    def preferred(self, laps):
        """Una referencia de vuelta entera no se elige por un recorte identificado."""
        return min(laps, key=lambda l: (bool(self.spans(l)), self.profile(l)[0] < 2, l.lap_time_ms))


def intersects(spans,a,b):
    return any(lo < b and hi > a for lo,hi in spans)
