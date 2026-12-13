"""Dashboard local en el navegador (solo 127.0.0.1). Sin dependencias externas."""
import json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from . import core, confidence, routes, consistency

PAGE = open(os.path.join(os.path.dirname(__file__), "page.html"), encoding="utf-8").read()


_LAPS = {}


def _load_cached(path):
    key = (path, os.path.getmtime(path))
    if key not in _LAPS:
        _LAPS[key] = core.load_lap(path)
    return _LAPS[key]


def _all_laps(data_dir):
    laps = []
    for root, _, files in os.walk(data_dir):
        if os.sep + "refs" in root + os.sep and os.path.basename(root) == "refs":
            continue
        for fn in sorted(files):
            if fn.endswith(".csv") and not root.endswith("refs"):
                try:
                    lap = _load_cached(os.path.join(root, fn))
                except Exception:
                    continue
                laps.append((os.path.relpath(os.path.join(root, fn), data_dir), lap))
    return laps


def index_laps(laps):
    """Circuito, sesion y numero de vuelta de cada vuelta guardada. Sesion: la que grabo el programa,
    o, en vueltas antiguas, un hueco de mas de 30 minutos entre vueltas."""
    import re, time as _t
    out = {}; groups = {}
    for rel, l in laps:
        groups.setdefault(core.lap_key(l), []).append((rel, l))
    for key, items in groups.items():
        items.sort(key=lambda p: os.path.basename(p[0]))
        best = min([l.lap_time_ms for _, l in items if core.reference_ok(l)] or [0])
        sid = 0; prev_ts = None; prev_s = None; n = 0
        for rel, l in items:
            m = re.search(r"lap_(\d{8})_(\d{6})_", rel)
            ts = _t.mktime(_t.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")) if m else (prev_ts or 0)
            if l.meta.get("session"):
                sess = "r" + l.meta["session"]
            else:
                if prev_ts is None or ts - prev_ts > 1800 or (prev_s or "").startswith("r"):
                    sid += 1
                sess = "g%d" % sid
            if sess != prev_s:
                n = 0
            n += 1
            prev_s = sess; prev_ts = ts
            lapn = int(l.meta["lap"]) if str(l.meta.get("lap", "")).isdigit() else n
            out[rel] = {"session": sess, "ts": _t.strftime("%d/%m/%Y %H:%M", _t.localtime(ts)), "lapn": lapn,
                        "valid": bool(l.valid), "best": bool(core.reference_ok(l) and l.lap_time_ms == best)}
    return out


def lap_rows(laps):
    ix = index_laps(laps)
    return [{"id": rel, "game": l.game, "track": l.track, "car": l.car, "lap_ms": l.lap_time_ms,
             "text": core.fmt_ms(l.lap_time_ms), "layout": l.meta.get("layout", ""), **ix[rel]} for rel, l in laps]


def make_state(data_dir):
    laps = _all_laps(data_dir)
    return laps


def lap_payload(data_dir, rel, mode):
    laps = _all_laps(data_dir)
    byid = dict(laps)
    if rel not in byid:
        return {"error": "vuelta no encontrada"}
    lap = byid[rel]
    same = [l for _, l in laps if core.lap_key(l) == core.lap_key(lap)]
    peers = [l for l in same if l is not lap and core.reference_ok(l)]
    eligible = [l for l in same if core.reference_ok(l)]
    comparison = routes.Comparison(eligible)
    ref = None
    label = ""
    external = False
    if mode == "imported":
        d = os.path.join(data_dir, "refs")
        cands = []
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.endswith(".csv"):
                    try:
                        r = core.load_lap(os.path.join(d, fn))
                    except (OSError, ValueError, TypeError, IndexError):
                        continue
                    if core.track_key(r) == core.track_key(lap) and core.reference_ok(r):
                        cands.append(r)
        if cands:
            ref = comparison.preferred(cands)
            label = "Vuelta de referencia importada"
            external = True
        else:
            label = "No hay una referencia importada utilizable para este circuito."
    elif mode == "ideal" and len(peers) > 1:
        ref = core.build_ideal(peers, comparison=comparison)
        label = ("Vuelta teórica (mejores tramos de otras %d vueltas)" % len(peers) if ref
                 else "No hay tramos comparables suficientes para una vuelta teórica completa.")
    elif peers:
        ref = comparison.preferred(peers)
        label = ("Tu mejor referencia de vuelta completa" if ref is not min(peers, key=lambda l: l.lap_time_ms) else "Tu mejor vuelta distinta de la seleccionada") if mode == "best" else "Solo hay otra vuelta utilizable; se muestra como referencia."
    if core.timing_samples(lap) is None:
        ref = None
        label = "La vuelta está guardada, pero sus muestras de cronómetro no permiten compararla."
    elif ref is None and not label:
        label = "Aún no hay otra vuelta utilizable en este circuito y coche."
    L = lap.track_len_m or (ref.track_len_m if ref else 0) or 5000.0
    a = core.resample(lap)
    b = core.resample(ref) if ref else None
    clean = confidence.clean_laps(same, lap)
    csum = {"n_clean": sum(l is not lap for l in clean), "level": None}
    zones = []
    corners = comparison.corners(ref) if ref else []
    if ref:
        hist = sorted([(r, l) for r, l in laps if core.lap_key(l) == core.lap_key(lap)], key=lambda p: p[0])
        conf, csum = confidence.assess(lap, ref, [l for _, l in hist], L, ref_external=external, comparison=comparison)
        cmap = {c["corner"]: c for c in conf}
        zones = core.corner_zones(lap, ref, L, corners)
        for z in zones:
            c = cmap.get(z["corner"], {})
            z["lost_ms"] = c.get("lost_ms", 0); z["noise_ms"] = c.get("noise_ms", 0)
            z["alerts"] = c.get("alerts", []); z["status"] = c.get("status", "ok")
            z["tips"] = [a["text"] for a in z["alerts"]]
            z["diag"] = c.get("diag"); z["extras"] = c.get("extras", [])
    ideal_lap = core.build_ideal(eligible, comparison=comparison) if len(eligible) > 1 else None
    mismatch = sorted(comparison.spans(lap) + (comparison.spans(ref) if ref else []))
    suspect = [dict(start_m=round(a*L,1), end_m=round(b*L,1)) for a,b in mismatch]
    geo_note = []
    dropped = max(getattr(ref, "_ideal_excluded", 0), getattr(ideal_lap, "_ideal_excluded", 0))
    if dropped:
        geo_note.append("Posibles recortes excluidos de la teórica: %d tramos" % dropped)
    if len(eligible) > 1 and ideal_lap is None:
        geo_note.append("Faltan tramos comparables para una teórica completa")
    if suspect:
        geo_note.append("Trazada no comparable en los tramos marcados. Se conserva el cronómetro")
    if getattr(ref, "_ideal_unverified", False) or getattr(ideal_lap, "_ideal_unverified", False) or (ref and (comparison.profile(lap)[0] < 2
            or not hasattr(ref, "_ideal_unverified") and comparison.profile(ref)[0] < 2)):
        geo_note.append("Sin trazadas suficientes para comprobar todos los recortes")
    trace = core.recorded_trace(lap, a["pos"])
    channels = lambda r: {k: [round(v, 3) for v in r[k]] for k in ("speed", "throttle", "brake", "steer", "gear")}
    return {"id": rel, "label": label, "game": lap.game, "track": lap.track, "car": lap.car,
            "track_len_m": L, "layout": lap.meta.get("layout", ""), "lap_ms": lap.lap_time_ms, "ref_ms": ref.lap_time_ms if ref else None,
            "n_laps_same_track": len(same), "ideal_ms": ideal_lap.lap_time_ms if ideal_lap else None,
            "sectors": None,  # no se graban los sectores oficiales; tercios de distancia no son sectores
            "you": channels(a), "ideal": channels(b) if b else None,
            "delta_ms": [round(x - y, 1) for x, y in zip(a["t_ms"], b["t_ms"])] if b else None,
            "map": trace,
            "map_note": ("Coordenadas antiguas: variante sin verificar" if lap.game == "AssettoCorsa" and lap.meta.get("coord_source") != "ac_xz"
                         else "Sin variante registrada" if lap.game == "AssettoCorsa" and not lap.meta.get("layout") else ""),
            "zones": zones, "consistency": consistency.build(lap, eligible, comparison, corners), "conf": csum, "suspect": suspect, "geo_note": ". ".join(geo_note)}


def serve(data_dir, port=8765, extra_state=None):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path); q = parse_qs(u.query)
            if u.path == "/":
                return self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            if u.path == "/api/laps":
                rows = lap_rows(_all_laps(data_dir))
                return self._send(200, json.dumps(rows).encode(), "application/json")
            if u.path == "/api/lap":
                p = lap_payload(data_dir, q.get("id", [""])[0], q.get("ref", ["ideal"])[0])
                return self._send(200, json.dumps(p).encode(), "application/json")
            self._send(404, b"no", "text/plain")

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    return srv


def export_html(data_dir, path):
    """Un solo .html con los datos dentro: se abre con doble clic, sin Python ni servidor."""
    laps = _all_laps(data_dir)
    rows = lap_rows(laps)
    pay = {}
    for rel, _ in laps:
        for ref in ("ideal", "best"):
            pay["%s|%s" % (rel, ref)] = lap_payload(data_dir, rel, ref)
        pay["%s|imported" % rel] = lap_payload(data_dir, rel, "imported")
    blob = json.dumps({"laps": rows, "lap": pay}, separators=(",", ":"))
    html = PAGE.replace("<script>\n", "<script>\nwindow.__EMBED__=" + blob + ";\n", 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return len(html)
