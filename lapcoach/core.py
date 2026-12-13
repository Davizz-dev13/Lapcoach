"""Nucleo comun: vueltas, guardado, analisis por curvas. Sin dependencias externas."""
import csv, math, os, time
from dataclasses import dataclass, field

N = 1200  # puntos por vuelta tras remuestrear por posicion (0..1)
FIELDS = ["pos", "t_ms", "speed", "throttle", "brake", "steer", "gear", "x", "y"]


@dataclass
class Lap:
    game: str
    car: str
    track: str
    track_len_m: float
    lap_time_ms: int
    samples: list = field(default_factory=list)  # tuplas segun FIELDS
    valid: bool = True
    meta: dict = field(default_factory=dict)      # contexto: neumatico, tiempo, temperatura de pista...


def track_key(lap):
    return lap.game, lap.track, lap.meta.get("layout", "")


def lap_key(lap):
    return (*track_key(lap), lap.car)


def recorded_trace(lap, grid):
    """Proyeccion de la vuelta seleccionada; nunca toma coordenadas de otra."""
    if not coverage_ok(lap):
        return None
    raw = timing_samples(lap) or lap.samples
    rows = sorted((r for r in raw if len(r) >= 9 and all(math.isfinite(v) for v in (r[0], *r[7:9]))),
                  key=lambda r: r[0])
    ps, xs, zs = [], [], []
    for r in rows:
        if 0 <= r[0] <= 1 and (not ps or r[0] > ps[-1]):
            ps.append(r[0]); xs.append(r[7]); zs.append(r[8])
    if len(ps) < 50 or ps[0] >= .03 or ps[-1] <= .97:
        return None
    if max(b-a for a,b in zip(ps, ps[1:])) > .04:
        return None
    w, h = max(xs)-min(xs), max(zs)-min(zs)
    scale = math.hypot(w, h)
    if scale < 10 or min(w, h) < scale * .02:
        return None
    if math.hypot(xs[-1]-xs[0], zs[-1]-zs[0]) > .20 * scale:
        return None
    if max(math.hypot(b-a, d-c) for a,b,c,d in zip(xs,xs[1:],zs,zs[1:])) > .12 * scale:
        return None
    return {"x": [round(_interp(ps, xs, p), 2) for p in grid],
            "y": [round(_interp(ps, zs, p), 2) for p in grid]}


def _interp(xs, ys, x):
    # xs creciente
    import bisect
    i = bisect.bisect_left(xs, x)
    if i <= 0:
        return ys[0]
    if i >= len(xs):
        return ys[-1]
    x0, x1 = xs[i - 1], xs[i]
    if x1 == x0:
        return ys[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - x0) / (x1 - x0)


def resample(lap, n=N):
    """Devuelve dict de listas de largo n, indexadas por posicion en pista (con cache por vuelta)."""
    c = getattr(lap, "_rs", None)
    if c is not None and c[0] == n and c[1] == len(lap.samples):
        return c[2]
    res = _resample(lap, n)
    try:
        lap._rs = (n, len(lap.samples), res)
    except Exception:
        pass
    return res


def timing_samples(lap):
    """Una pasada cronometrada coherente; conserva intactas las filas del CSV."""
    if hasattr(lap, "_timing_samples"):
        return lap._timing_samples
    lap._timing_samples = _timing_samples(lap)
    return lap._timing_samples


def _timing_samples(lap):
    duration = lap.lap_time_ms
    if not coverage_ok(lap) or duration <= 0:
        return None
    rows = lap.samples
    if not all(math.isfinite(v) for r in rows for v in r):
        return None
    edge_ms = min(2000, duration * .03)
    # En meta el contador puede adelantarse al reinicio de iCurrentTime.
    # Solo quita el prefijo si TODO lo anterior es una cola de la vuelta previa.
    for i, (p, t, *_) in enumerate(rows):
        if p < .03 and 0 <= t <= edge_ms:
            if i and not all(r[0] < .03 and r[1] >= duration * .5 for r in rows[:i]):
                return None
            rows = rows[i:]
            break
        if p >= .03 or t < 0:
            return None
    else:
        return None
    clean = []
    for i, r in enumerate(rows):
        p, t = r[:2]
        if clean:
            p0, t0 = clean[-1][:2]
            # Algunas lecturas ven el cruce antes de que cambie completedLaps.
            if p0 > .97 and p < .03:
                if all(q[0] < .03 and (0 <= q[1] <= edge_ms or abs(q[1] - duration) <= edge_ms)
                       for q in rows[i:]):
                    break
                return None  # mas de una pasada en un solo CSV
            if t < t0:
                return None
            if p <= p0:
                continue
        if not 0 <= t <= duration + edge_ms:
            return None
        clean.append(r)
    if len(clean) < 2 or clean[-1][0] <= .97 or abs(clean[-1][1] - duration) > edge_ms:
        return None
    if clean[-1][1] <= clean[0][1]:
        return None
    return clean


def reference_ok(lap):
    return lap.valid and timing_samples(lap) is not None


def _resample(lap, n=N):
    timed = timing_samples(lap)
    rows = timed if timed is not None else lap.samples
    s = sorted((tuple(r) + (0.0,) * (len(FIELDS) - len(r)) for r in rows
                if all(math.isfinite(v) for v in r)), key=lambda r: r[0])
    pos, out = [], []
    for r in s:
        if not pos or r[0] > pos[-1]:
            pos.append(r[0]); out.append(r)
    grid = [i / (n - 1) for i in range(n)]
    res = {"pos": grid}
    for j, k in enumerate(FIELDS[1:], start=1):
        vals = [r[j] for r in out] or [0.0]
        if k == "t_ms" and timed is not None:
            # Usa los extremos del tiempo oficial sin desplazar los puntos interiores.
            xs = [0.0] + [p for p in pos if 0 < p < 1] + [1.0]
            ys = [0.0] + [min(v, lap.lap_time_ms) for p, v in zip(pos, vals) if 0 < p < 1] + [lap.lap_time_ms]
            res[k] = [_interp(xs, ys, p) for p in grid]
        else:
            res[k] = [_interp(pos, vals, p) for p in grid]
    return res


def coverage_ok(lap):
    ps = [r[0] for r in lap.samples]
    if len(ps) < 50:
        return False
    return min(ps) < 0.03 and max(ps) > 0.97


# ---------- guardado ----------
def lap_dir(base, lap):
    safe = lambda s: "".join(c if c.isalnum() or c in "-_" else "_" for c in s) or "x"
    return os.path.join(base, safe(lap.game), safe(lap.track), safe(lap.car))


def save_lap(base, lap, when=None):
    d = lap_dir(base, lap)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "lap_%s_%d.csv" % (time.strftime("%Y%m%d_%H%M%S", time.localtime(when)), lap.lap_time_ms))
    stem, ext = os.path.splitext(path)
    n = 0
    while True:
        try:
            f = open(path, "x", newline="")
            break
        except FileExistsError:
            n += 1
            path = "%s_%03d%s" % (stem, n, ext)
    with f:
        extra = "".join(" meta_%s=%s" % (k, str(v).replace(" ", "_")) for k, v in sorted(lap.meta.items()))
        f.write("# game=%s car=%s track=%s track_len_m=%.1f lap_time_ms=%d valid=%d%s\n" % (
            lap.game, lap.car, lap.track, lap.track_len_m, lap.lap_time_ms, 1 if lap.valid else 0, extra))
        w = csv.writer(f); w.writerow(FIELDS)
        w.writerows(lap.samples)
    return path


def load_lap(path):
    with open(path, newline="") as f:
        head = f.readline().strip().lstrip("# ")
        meta = dict(p.split("=", 1) for p in head.split(" ") if "=" in p)
        rows = [tuple(float(x) for x in r) for r in list(csv.reader(f))[1:]]
        rows = [r + (0.0,) * (len(FIELDS) - len(r)) for r in rows]
    return Lap(meta.get("game", "?"), meta.get("car", "?"), meta.get("track", "?"),
               float(meta.get("track_len_m", 0)), int(meta.get("lap_time_ms", 0)), rows,
               valid=meta.get("valid", "1") != "0",
               meta={k[5:]: v for k, v in meta.items() if k.startswith("meta_")})


def best_lap(base, game, track, car, layout=""):
    d = os.path.join(base, *[("".join(c if c.isalnum() or c in "-_" else "_" for c in s) or "x")
                              for s in (game, track, car)])
    if not os.path.isdir(d):
        return None
    best = None
    for fn in os.listdir(d):
        if fn.endswith(".csv"):
            try:
                lap = load_lap(os.path.join(d, fn))
            except Exception:
                continue
            if lap.meta.get("layout", "") == layout and reference_ok(lap) and (best is None or lap.lap_time_ms < best.lap_time_ms):
                best = lap
    return best


# ---------- analisis ----------
def _smooth(v, w=5):
    n = len(v); out = []
    for i in range(n):
        a, b = max(0, i - w), min(n, i + w + 1)
        out.append(sum(v[a:b]) / (b - a))
    return out


_CORNER_CACHE = {}


def find_corners(ref):
    """Curvas a partir de la vuelta de referencia (con cache por contenido)."""
    key = (len(ref["speed"]), round(sum(ref["speed"][::7]), 3))
    if key not in _CORNER_CACHE:
        if len(_CORNER_CACHE) > 64:
            _CORNER_CACHE.clear()
        _CORNER_CACHE[key] = _find_corners(ref)
    return [dict(c) for c in _CORNER_CACHE[key]]


def _find_corners(ref):
    """Curvas a partir de la vuelta de referencia: minimos de velocidad con caida clara."""
    kf = len(ref["speed"]) / 600.0   # los umbrales estan pensados para 600 puntos
    W = lambda v: max(1, int(round(v * kf)))
    sp = _smooth(ref["speed"], W(4))
    n = len(sp)
    cand = []
    for i in range(W(3), n - W(3)):
        if sp[i] <= min(sp[i - W(3):i + W(3) + 1]):
            lo = max(sp[max(0, i - W(60)):i + 1]); hi = max(sp[i:i + W(60) + 1])
            if min(lo, hi) - sp[i] >= 15:
                cand.append(i)
    merged = []
    for i in cand:
        if merged and i - merged[-1] < W(12):
            if sp[i] < sp[merged[-1]]:
                merged[-1] = i
        else:
            merged.append(i)
    corners = []
    for k, a in enumerate(merged):
        s = a
        lim = merged[k - 1] if k else 0
        while s > max(lim, a - W(70)) and sp[s - 1] >= sp[s]:
            s -= 1
        e = a
        lim2 = merged[k + 1] if k + 1 < len(merged) else n - 1
        while e < min(lim2, a + W(70)) and sp[e + 1] >= sp[e]:
            e += 1
        corners.append({"n": k + 1, "start": s, "apex": a, "end": e})
    # evita solapes
    for k in range(len(corners) - 1):
        if corners[k]["end"] > corners[k + 1]["start"]:
            mid = (corners[k]["end"] + corners[k + 1]["start"]) // 2
            corners[k]["end"] = corners[k + 1]["start"] = mid
    for k, c in enumerate(corners):
        prev_end = corners[k - 1]["end"] if k else 0
        c["pre"] = max(prev_end, c["start"] - W(15))   # la frenada puede empezar antes del pico de velocidad de la referencia
    return corners


def _metrics(r, c):
    s, a, e = c["start"], c["apex"], c["end"]
    p0 = c.get("pre", s)
    brk_on = next((i for i in range(p0, a + 1) if r["brake"][i] > 0.10), a)
    thr_on = next((i for i in range(a, e + 1) if r["throttle"][i] > 0.90), e)
    peak = max(r["brake"][s:a + 1] or [0])
    trail = sum(1 for i in range(a, e + 1) if r["brake"][i] > 0.05)
    st = r["steer"][s:e + 1]
    d = [st[i + 1] - st[i] for i in range(len(st) - 1)]
    corr = 0; last = 0
    for x in d:
        if abs(x) > 0.004 * 600 / N:
            sg = 1 if x > 0 else -1
            if last and sg != last:
                corr += 1
            last = sg
    pk = max(range(s, a + 1), key=lambda i: r["brake"][i]) if a >= s else s
    rel = max([r["brake"][i] - r["brake"][i + 1] for i in range(pk, min(e, len(r["brake"]) - 1))] or [0.0]) if peak > 0.3 else 0.0
    thr_rate = max([r["throttle"][i + 1] - r["throttle"][i] for i in range(a, min(e, len(r["throttle"]) - 1))] or [0.0])
    sx = r["steer"][a:e + 1]; corx = 0; lastx = 0
    for i in range(len(sx) - 1):
        x = sx[i + 1] - sx[i]
        if abs(x) > 0.004 * 600 / N:
            sgx = 1 if x > 0 else -1
            if lastx and sgx != lastx: corx += 1
            lastx = sgx
    se = r["steer"][s:a + 1]; corn = 0; lastn = 0
    for i in range(len(se) - 1):
        x = se[i + 1] - se[i]
        if abs(x) > 0.004 * 600 / N:
            sgn = 1 if x > 0 else -1
            if lastn and sgn != lastn: corn += 1
            lastn = sgn
    steer_x = sum(abs(v) for v in sx) / max(1, len(sx))
    return {"corn": corn, "steer_x": steer_x, "rel": rel, "thr_rate": thr_rate, "corx": corx, "brk_on": brk_on, "thr_on": thr_on, "min_speed": min(r["speed"][s:e + 1]),
            "gear_apex": round(r["gear"][a]), "gear_min": min(round(v) for v in r["gear"][s:e + 1]),
            "peak_brake": peak, "trail": trail, "corr": corr,
            "t": r["t_ms"][e] - r["t_ms"][p0], "t_entry": r["t_ms"][a] - r["t_ms"][p0],
            "t_exit": r["t_ms"][e] - r["t_ms"][a], "v_end": r["speed"][e]}


def analyze(lap, ref_lap, track_len_m=None, top=5):
    """Compara lap con ref_lap. Devuelve (lista de curvas con consejos, delta total ms)."""
    L = track_len_m or lap.track_len_m or ref_lap.track_len_m or 5000.0
    a, b = resample(lap), resample(ref_lap)
    corners = reference_corners(ref_lap)
    out = []
    for c in corners:
        ma, mb = _metrics(a, c), _metrics(b, c)
        lost = ma["t"] - mb["t"]
        tips = []
        dm_brk = (ma["brk_on"] - mb["brk_on"]) / (N - 1) * L
        dm_thr = (ma["thr_on"] - mb["thr_on"]) / (N - 1) * L
        dv = ma["min_speed"] - mb["min_speed"]
        if dm_brk <= -8:
            tips.append("frenas %d m antes que la referencia" % round(-dm_brk))
        elif dm_brk >= 8:
            tips.append("frenas %d m mas tarde que la referencia" % round(dm_brk))
            if dv <= -4:
                tips.append("y llegas pasado: pierdes velocidad en el vertice")
        if dv <= -4 and dm_brk > -8:
            tips.append("velocidad minima %d km/h menor que la referencia" % round(-dv))
        elif dv >= 4 and lost > 20:
            tips.append("llevas mas velocidad en el vertice (+%d km/h) pero pierdes en la salida o la entrada" % round(dv))
        if dm_thr >= 8:
            tips.append("aceleras a fondo %d m mas tarde en la salida" % round(dm_thr))
        if ma["peak_brake"] < mb["peak_brake"] - 0.2 and lost > 20:
            tips.append("frenada mas suave (pico %d%% vs %d%%)" % (round(ma["peak_brake"] * 100), round(mb["peak_brake"] * 100)))
        if ma["trail"] - mb["trail"] >= 12 * N / 600:
            tips.append("sigues con freno despues del vertice mas que en la referencia")
        if ma["corr"] - mb["corr"] >= 10:
            tips.append("muchas correcciones de volante (%d vs %d)" % (ma["corr"], mb["corr"]))
        dg = ma["gear_apex"] - mb["gear_apex"]
        if dg >= 1 and lost > 20:
            tips.append("vas una marcha mas larga que la referencia en el vertice (%da vs %da)" % (ma["gear_apex"], mb["gear_apex"]))
        elif dg <= -1 and lost > 20:
            tips.append("vas una marcha mas corta que la referencia en el vertice (%da vs %da)" % (ma["gear_apex"], mb["gear_apex"]))
        out.append({"corner": c["n"], "pos_m": round(b["pos"][c["apex"]] * L), "lost_ms": lost,
                    "tips": tips, "min_speed": round(ma["min_speed"]), "ref_min_speed": round(mb["min_speed"]),
                    "gear_apex": ma["gear_apex"], "ref_gear_apex": mb["gear_apex"]})
    out.sort(key=lambda x: -x["lost_ms"])
    return out[:top], lap.lap_time_ms - ref_lap.lap_time_ms, len(corners)


def fmt_ms(ms):
    m, r = divmod(int(abs(ms)), 60000)
    return "%s%d:%06.3f" % ("-" if ms < 0 else "", m, r / 1000)


def load_history(base, game, track, car):
    """Todas las vueltas guardadas de ese juego, circuito y coche, de la mas antigua a la mas nueva."""
    d = os.path.join(base, *[("".join(c if c.isalnum() or c in "-_" else "_" for c in s) or "x") for s in (game, track, car)])
    out = []
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".csv"):
                try:
                    out.append(load_lap(os.path.join(d, fn)))
                except Exception:
                    pass
    return out


def report(lap, ref_lap, top=5, history=None, only_reliable=True):
    if history is not None:
        from . import confidence
        res, summ = confidence.assess(lap, ref_lap, history, lap.track_len_m or ref_lap.track_len_m)
        head = ["%s | %s | %s" % (lap.game, lap.track, lap.car),
                "Vuelta %s   mejor %s   diferencia %+.3f s   (%d curvas, %d vueltas limpias de comparacion)" % (
                    fmt_ms(lap.lap_time_ms), fmt_ms(ref_lap.lap_time_ms), (lap.lap_time_ms - ref_lap.lap_time_ms) / 1000.0, len(res), summ["n_clean"])]
        return "\n".join(head + confidence.report_lines(res, summ, only_reliable))
    res, delta, ncorn = analyze(lap, ref_lap, top=top)
    lines = ["%s | %s | %s" % (lap.game, lap.track, lap.car),
             "Vuelta %s   mejor %s   diferencia %+.3f s   (%d curvas detectadas)" % (
                 fmt_ms(lap.lap_time_ms), fmt_ms(ref_lap.lap_time_ms), delta / 1000.0, ncorn)]
    shown = [r for r in res if r["lost_ms"] > 15]
    if not shown:
        lines.append("No pierdes mas de 0.015 s en ninguna curva frente a tu mejor vuelta.")
    for r in shown:
        why = "; ".join(r["tips"]) if r["tips"] else "sin causa clara en freno, velocidad o gas (mira trazada)"
        lines.append("  Curva %d (a %d m): pierdes %.3f s -> %s" % (r["corner"], r["pos_m"], r["lost_ms"] / 1000.0, why))
    return "\n".join(lines)


class LapRecorder:
    """Recibe muestras en vivo y emite vueltas completas al cambiar el numero de vuelta."""

    def __init__(self, game, car, track, track_len_m=0.0):
        self.game, self.car, self.track, self.track_len_m = game, car, track, track_len_m
        self.cur = []; self.cur_num = None; self.invalid = False; self.skip_first = True
        self.dist = 0.0; self.last_t = None; self.meta = {}
        self.note = None  # "skip" | "notime" | "nocov" tras cerrar una vuelta sin guardar

    def feed(self, lap_num, pos, t_ms, speed, thr, brk, steer, gear, valid=True, last_lap_ms=0, x=0.0, y=0.0, meta=None):
        done = None
        if self.cur_num is not None and lap_num != self.cur_num:
            if self.skip_first:
                self.note = "skip"
            elif last_lap_ms <= 0:
                self.note = "notime"
            else:
                L = self.track_len_m or self.dist
                lap = Lap(self.game, self.car, self.track, L, int(last_lap_ms),
                          self.cur, valid=not self.invalid, meta=dict(self.meta))
                if coverage_ok(lap):
                    done = lap
                else:
                    self.note = "nocov"
            self.skip_first = False
            self.cur = []; self.invalid = False; self.dist = 0.0
        self.cur_num = lap_num
        if meta:
            self.meta.update({k: v for k, v in meta.items() if v not in (None, "")})
        if self.last_t is not None and 0 < t_ms - self.last_t < 500:
            self.dist += speed / 3.6 * (t_ms - self.last_t) / 1000.0
        self.last_t = t_ms
        if not valid:
            self.invalid = True
        if 0.0 <= pos <= 1.0:
            self.cur.append((pos, t_ms, speed, thr, brk, steer, gear, x, y))
        return done


# ---------- referencia "ideal" ----------
def build_ideal(laps, n=N, comparison=None):
    """Mejores tramos de tus vueltas, sin los recortes que se han podido contrastar."""
    from .routes import Comparison, intersects
    laps = [l for l in laps if reference_ok(l)]
    if not laps:
        return None
    comparison = comparison or Comparison(laps)
    best = comparison.preferred(laps)
    rs = [resample(l, n) for l in laps]
    profiles = [comparison.profile(l) for l in laps]
    rb = resample(best, n)
    cs = find_corners(rb)
    cuts = sorted({0, n - 1, *(c[k] for c in cs for k in ("start", "end"))})
    out = {k: [] for k in FIELDS}
    t0 = 0.0
    excluded = set()
    unverified = False
    for a, b in zip(cuts, cuts[1:]):
        f0, f1 = a/(n-1), b/(n-1)
        good = []
        for i,(count,spans) in enumerate(profiles):
            if intersects(spans,f0,f1):
                excluded.add((a,b))
            else:
                good.append(i)
        if not good:
            # No rellenar un hueco con un tramo atajado ni vender un tiempo imposible.
            return None
        checked = [i for i in good if profiles[i][0] >= 2]
        j = min(checked or good, key=lambda i: rs[i]["t_ms"][b] - rs[i]["t_ms"][a])
        unverified |= not checked
        r = rs[j]; base = r["t_ms"][a]
        for i in range(a, b):
            for k in FIELDS:
                out[k].append(t0 + r["t_ms"][i] - base if k == "t_ms" else r[k][i])
        t0 += r["t_ms"][b] - base
    for k in FIELDS:
        out[k].append(t0 if k == "t_ms" else rb[k][-1])
    total = int(round(t0))
    if total <= 0:
        return None
    lap = Lap(best.game, best.car, best.track, best.track_len_m, total,
              [tuple(out[k][i] for k in FIELDS) for i in range(len(out["pos"]))], meta=dict(best.meta))
    lap._ideal_corners = cs
    lap._ideal_unmatched = []
    lap._ideal_excluded = len(excluded)
    lap._ideal_unverified = unverified
    return lap


def reference_corners(ref_lap):
    """Las curvas de una referencia compuesta son las de la vuelta que fijo sus cortes."""
    if hasattr(ref_lap, "_ideal_corners"):
        return [dict(c) for c in ref_lap._ideal_corners]
    return find_corners(resample(ref_lap))


def corner_zones(lap, ref_lap, L=None, corners=None):
    """Por curva: donde frenas, giras, pasas el vertice y aceleras, tu vuelta vs la referencia (metros)."""
    L = L or lap.track_len_m or ref_lap.track_len_m or 5000.0
    a, b = resample(lap), resample(ref_lap)
    rows = []
    for c in (reference_corners(ref_lap) if corners is None else corners):
        def zone(r):
            s, ap, e = c["start"], c["apex"], c["end"]
            p0 = c.get("pre", s)
            brk = next((i for i in range(p0, ap + 1) if r["brake"][i] > 0.10), ap)
            mx = max(abs(x) for x in r["steer"][p0:e + 1]) or 1e-9
            turn = next((i for i in range(p0, ap + 1) if abs(r["steer"][i]) > 0.3 * mx), ap)
            vtx = min(range(s, e + 1), key=lambda i: r["speed"][i])
            thr = next((i for i in range(vtx, e + 1) if r["throttle"][i] > 0.90), e)
            return {"brake": brk, "turn": turn, "apex": vtx, "throttle": thr}
        za, zb = zone(a), zone(b)
        m = lambda i: round(i / (N - 1) * L, 1)
        rows.append({"corner": c["n"], "idx": {"you": za, "ideal": zb},
                     "you": {k: m(v) for k, v in za.items()},
                     "ideal": {k: m(v) for k, v in zb.items()},
                     "delta_m": {k: round(m(za[k]) - m(zb[k]), 1) for k in za},
                     "min_speed": [round(min(a["speed"][c["start"]:c["end"] + 1])),
                                   round(min(b["speed"][c["start"]:c["end"] + 1]))],
                     "gear": [round(a["gear"][za["apex"]]), round(b["gear"][zb["apex"]])],
                     "start_m": m(c.get("pre", c["start"])), "end_m": m(c["end"])})
    return rows
