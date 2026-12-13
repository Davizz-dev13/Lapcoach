import os, socket, struct, sys, tempfile, threading, time, json, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from lapcoach import core, sim, sources, live, dashboard

GOOD = dict(grip=1.0, brake=1.0, exit=1.0)
BAD = dict(grip=0.965, brake=0.62, exit=0.6)


def laps_via_f1(specs, port):
    """Manda vueltas simuladas como paquetes UDP reales por un socket y las recoge con el lector real."""
    got = []; stop = threading.Event(); d = tempfile.mkdtemp()
    th = threading.Thread(target=live.run_live, args=("f1", d, lambda l, p: got.append(l), port, stop), daemon=True)
    th.start(); time.sleep(0.4)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); dst = ("127.0.0.1", port)
    tx.sendto(sim.f1_session(), dst)
    last = 0; frame = 0
    for n, kw in enumerate(specs):
        samples, ms = sim.sim_lap(seed=n + 1, **kw)
        for s in samples[::3]:
            frame += 1
            tx.sendto(sim.f1_motion(s, frame), dst)
            tx.sendto(sim.f1_lap(s, n + 1, last, frame=frame), dst)
            tx.sendto(sim.f1_tel(s, frame), dst)
            if frame % 20 == 0:
                time.sleep(0.002)
        last = ms
    s0 = sim.sim_lap(seed=99, **GOOD)[0][0]
    tx.sendto(sim.f1_lap(s0, len(specs) + 1, last, frame=frame + 1), dst); tx.sendto(sim.f1_tel(s0, frame + 1), dst)
    time.sleep(0.8); stop.set()
    return got, d


def test_struct_sizes():
    s = sim.sim_lap(0)[0][0]
    assert sources.HDR.size == 29
    assert len(sim.f1_lap(s, 1, 0)) == 1399
    assert len(sim.f1_tel(s)) == 1448
    assert len(sim.f1_motion(s)) == 1325
    assert len(sim.f1_session()) == 926


def test_sim_is_realistic():
    s, ms = sim.sim_lap(1)
    assert 80000 < ms < 100000, ms
    sp = [r[2] for r in s]
    assert 40 < min(sp) and 250 < max(sp) < 345
    # sin saltos bruscos: velocidad entre muestras a 60 Hz
    assert max(abs(a[2] - b[2]) for a, b in zip(s, s[1:])) < 8
    assert max(abs(a[4] - b[4]) for a, b in zip(s, s[1:])) < 0.2
    assert max(r[4] for r in s) > 0.8 and sum(1 for r in s if r[3] > 0.95) > len(s) * 0.3


def test_f1_udp_end_to_end():
    got, d = laps_via_f1([GOOD, BAD, GOOD], 29555)
    assert len(got) == 2, len(got)
    assert abs(got[0].track_len_m - sim.TRACK_LEN) < 1
    assert any(abs(r[7]) > 1 for r in got[0].samples), "sin coordenadas"
    slow, fast = (got[0], got[1]) if got[0].lap_time_ms > got[1].lap_time_ms else (got[1], got[0])
    print(core.report(slow, fast))
    assert slow.lap_time_ms > fast.lap_time_ms


def test_detects_known_errors():
    ref, rms = sim.sim_lap(seed=1, **GOOD)
    bad, bms = sim.sim_lap(seed=2, **BAD)
    L = sim.TRACK_LEN
    r = core.Lap("DEMO", "c", "t", L, rms, ref); b = core.Lap("DEMO", "c", "t", L, bms, bad)
    res, delta, n = core.analyze(b, r, top=20)
    assert n >= 8, n
    assert delta > 1500, delta
    z = core.corner_zones(b, r, L)
    early = sum(1 for k in z if k["delta_m"]["brake"] < -4)
    late = sum(1 for k in z if k["delta_m"]["throttle"] > 5)
    assert early >= 6, (early, n, [k['delta_m']['brake'] for k in z])
    assert not any(k['delta_m']['brake'] > 8 for k in z), [k['delta_m']['brake'] for k in z]
    assert late >= n // 2, (late, n)     # aceleras mas tarde en la mayoria
    joined = " ".join(t for x in res for t in x["tips"])
    assert "antes" in joined and "mas tarde" in joined, joined
    # una vuelta contra si misma: sin tiempo perdido ni distancias
    same = core.analyze(r, r, top=20)[0]
    assert all(abs(x["lost_ms"]) < 1 for x in same)


def test_ideal_not_slower_than_best():
    laps = []
    for i, kw in enumerate([dict(grip=.98, brake=.85, exit=1), dict(grip=1, brake=1, exit=.7), dict(grip=.97, brake=1, exit=1), GOOD]):
        s, ms = sim.sim_lap(seed=i + 3, **kw); laps.append(core.Lap("DEMO", "c", "t", sim.TRACK_LEN, ms, s))
    ideal = core.build_ideal(laps)
    assert ideal.lap_time_ms <= min(l.lap_time_ms for l in laps) + 5, (ideal.lap_time_ms, min(l.lap_time_ms for l in laps))


def test_ac_parser_and_recorder():
    rec = core.LapRecorder("AssettoCorsa", "car", "trk")
    out = []; last = 0
    for n in range(3):
        samples, ms = sim.sim_lap(seed=n + 1)
        for s in samples[::2]:
            p = sources.parse_ac(*sim.ac_buffers(s, n, last))
            assert p and p["speed"] > 0 and p["car"] == "ks_ferrari_488_gt3" and p["track"] == "monza"
            assert abs(p["x"] - s[7]) < 1e-2
            lap = rec.feed(p["lap_num"], p["pos"], p["t_ms"], p["speed"], p["thr"], p["brk"], p["steer"], p["gear"], True, p["last_lap_ms"], p["x"], p["y"])
            if lap: out.append(lap)
        last = ms
    p = sources.parse_ac(*sim.ac_buffers(sim.sim_lap(0)[0][5], 3, last))
    lap = rec.feed(3, p["pos"], p["t_ms"], p["speed"], p["thr"], p["brk"], p["steer"], p["gear"], True, last)
    if lap: out.append(lap)
    assert len(out) == 2, len(out)
    assert 5100 < out[0].track_len_m < 5500, out[0].track_len_m
    assert sources.parse_ac(*sim.ac_buffers(sim.sim_lap(0)[0][5], 0, 0, status=0)) is None


def test_ac_layouts_and_steer():
    s = sim.sim_lap(0)[0][3000]
    p = sources.parse_ac(*sim.ac_buffers(s, 1, 0, track_layout="gp"))
    assert abs(p["x"] - s[7]) < 1e-2 and abs(p["y"] - s[8]) < 1e-2
    assert p["meta"]["layout"] == "gp"
    # Antes se interpretaba X como un entero: si sus bits eran 1..60 saltaba a Y/Z/penaltyTime.
    ph, gr, st = sim.ac_buffers(s, 1, 0, track_layout="gp")
    gr = bytearray(gr)
    struct.pack_into("<Ifff", gr, 252, 1, 77.0, 123.0, 456.0)
    p = sources.parse_ac(ph, gr, st[:200])
    assert 0 < p["x"] < 1e-40 and p["y"] == 123 and "layout" not in p["meta"]
    n = sources.SteerNorm()
    out = [n(sim.sim_lap(0)[0][i][5] * 270.0) for i in range(0, 5000, 7)]   # volante en grados
    assert max(abs(v) for v in out) <= 1.0001 and max(abs(v) for v in out) > 0.8
    n2 = sources.SteerNorm()
    assert abs(n2(0.5) - 0.5) < 1e-9
    # paginas reales mas pequenas/grandes que las simuladas: los minimos exigidos caben en la pagina mas corta conocida
    assert all(sz <= 400 for _, _, sz in sources.AC_PAGES)


def test_live_notes():
    from lapcoach import live
    assert set(live.NOTES) == {"skip", "notime", "nocov"}
    rec = core.LapRecorder("AssettoCorsa", "car", "trk", track_len_m=5000)
    samples, ms = sim.sim_lap(seed=1)
    # vuelta de salida: se descarta con aviso y sin guardar
    for s in samples[::5]:
        rec.feed(0, s[0], s[1], s[2], s[3], s[4], s[5], s[6], True, 0)
    assert rec.feed(1, 0.0, 10, 100, 0.5, 0, 0.0, 3, True, ms) is None and rec.note == "skip"
    rec.note = None
    # vuelta cronometrada completa: se guarda al cruzar meta (cambia el numero)
    for s in samples[::5]:
        assert rec.feed(1, s[0], s[1], s[2], s[3], s[4], s[5], s[6], True, ms) is None
    lap = rec.feed(2, 0.0, 10, 100, 0.5, 0, 0.0, 3, True, ms)
    assert lap is not None and rec.note is None
    # vuelta cerrada con telemetria incompleta: no se guarda y avisa
    for s in samples[:10]:
        rec.feed(2, s[0], s[1], s[2], s[3], s[4], s[5], s[6], True, ms)
    assert rec.feed(3, 0.0, 10, 100, 0.5, 0, 0.0, 3, True, ms) is None and rec.note == "nocov"
    rec.note = None
    # vuelta cerrada sin tiempo del juego: no se guarda y avisa
    for s in samples[:10]:
        rec.feed(3, s[0], s[1], s[2], s[3], s[4], s[5], s[6], True, ms)
    assert rec.feed(4, 0.0, 10, 100, 0.5, 0, 0.0, 3, True, 0) is None and rec.note == "notime"


def test_export_html():
    d = tempfile.mkdtemp()
    for i, kw in enumerate([GOOD, BAD]):
        s, ms = sim.sim_lap(seed=i + 1, **kw); core.save_lap(d, core.Lap("DEMO", "c", "t", sim.TRACK_LEN, ms, s)); time.sleep(1.05)
    out = os.path.join(d, "x.html"); n = dashboard.export_html(d, out)
    h = open(out, encoding="utf-8").read()
    assert "window.__EMBED__=" in h and h.count("<script>") == 1 and n > 100000


def test_dashboard_api():
    d = tempfile.mkdtemp()
    for i, kw in enumerate([BAD, dict(grip=.985, brake=.9, exit=.8), GOOD]):
        s, ms = sim.sim_lap(seed=i + 1, **kw); core.save_lap(d, core.Lap("DEMO", "c", "t", sim.TRACK_LEN, ms, s)); time.sleep(1.05)
    srv = dashboard.serve(d, 8799)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:8799"
    rows = json.load(urllib.request.urlopen(base + "/api/laps"))
    assert len(rows) == 3
    for ref in ("ideal", "best", "imported"):
        p = json.load(urllib.request.urlopen(base + "/api/lap?id=" + urllib.request.quote(rows[0]["id"]) + "&ref=" + ref))
        if ref == "imported":
            assert p["ref_ms"] is None and p["delta_ms"] is None
            continue
        assert len(p["you"]["speed"]) == core.N == len(p["delta_ms"]) and p["zones"] and p["map"], ref
        assert p["delta_ms"][0] == 0 and p["delta_ms"][-1] == p["lap_ms"] - p["ref_ms"]
        assert p["sectors"] is None
    assert b"Lapcoach" in urllib.request.urlopen(base + "/").read()
    srv.shutdown()


def _mk(seed, meta=None, valid=True, **kw):
    s, ms = sim.sim_lap(seed=seed, **kw)
    return core.Lap("T", "c", "t", sim.TRACK_LEN, ms, s, valid=valid, meta=meta or {})


def test_no_false_alarms_on_normal_variation():
    from lapcoach import confidence
    laps = [_mk(i + 1, grip=1.0, brake=0.97 - 0.01 * (i % 3), exit=0.97) for i in range(8)]
    ref = min(laps, key=lambda l: l.lap_time_ms)
    alta = 0
    for l in laps:
        if l is ref:
            continue
        res, summ = confidence.assess(l, ref, laps)
        alta += sum(1 for r in res for a in r["alerts"] if a["level"] == "alta")
    assert summ["n_clean"] >= 5
    assert alta == 0, alta


def test_real_habit_is_flagged_with_reasons():
    from lapcoach import confidence
    ref = _mk(1, grip=1.0, brake=0.97, exit=0.97)                      # referencia importada, no es una de tus vueltas
    habit = [_mk(20 + i, grip=0.985, brake=0.8, exit=0.6) for i in range(6)]
    res, summ = confidence.assess(habit[-1], ref, habit, ref_external=True)
    alts = [a for r in res for a in r["alerts"] if a["level"] == "alta"]
    assert alts and all(a["why"] for a in alts)
    assert any(a["habit"] or a["repeats"] >= 2 for a in alts)
    assert sum(1 for r in res if sum(1 for a in r["alerts"] if a["root"]) > 1) == 0   # una sola causa raiz


def test_brake_alerts_need_entry_loss():
    from lapcoach import confidence
    ref = _mk(1, grip=1.0, brake=0.97, exit=0.97)
    laps = [_mk(30 + i, grip=0.985, brake=0.8, exit=0.7) for i in range(6)]
    res, _ = confidence.assess(laps[-1], ref, laps, ref_external=True)
    n = 0
    for r in res:
        for a in r["alerts"]:
            if a["cause"] in ("brk_early", "brk_late"):
                n += 1
                assert a["strict"] or a["level"] == "baja"
                assert a["classic_level"] in ("baja", "media", "alta")
                if len(r["alerts"]) > 1: assert r["alerts"][0]["cause"] not in ("brk_early", "brk_late") or all(x["cause"] in ("brk_early", "brk_late") for x in r["alerts"])
    print("brake alerts", n)


def test_lap_menu_persists_across_sessions():
    d = tempfile.mkdtemp(); now = time.time()
    for track, t0, n in (("A", now - 5 * 86400, 3), ("A", now - 600, 2), ("B", now - 86400, 2)):
        for k in range(n):
            l = _mk(k + 1, valid=(k != 1)); l.track = track; l.meta = {"session": time.strftime("%Y%m%d_%H%M%S", time.localtime(t0)), "lap": k + 1}
            core.save_lap(d, l, when=t0 + k * 90)
    rows = dashboard.lap_rows(dashboard._all_laps(d))
    assert len(rows) == 7 and {r["track"] for r in rows} == {"A", "B"}
    a = [r for r in rows if r["track"] == "A"]
    assert len({r["session"] for r in a}) == 2 and sorted(r["lapn"] for r in a if r["session"] == a[0]["session"]) in ([1, 2], [1, 2, 3])
    assert any(not r["valid"] for r in rows) and sum(1 for r in a if r["best"]) == 1
    best = core.best_lap(d, "T", "A", "c")
    assert best is not None and best.valid


def test_context_and_invalid_laps_excluded():
    from lapcoach import confidence
    a = _mk(1, {"tyre": "Soft"}); b = _mk(2, {"tyre": "Soft"}); c = _mk(3, {"tyre": "Wet"})
    d = _mk(4, {"tyre": "Soft"}, valid=False)
    out = confidence.clean_laps([a, b, c, d], a)
    assert b in out and c not in out and d not in out
    res, summ = confidence.assess(_mk(5, {"tyre": "Soft"}, grip=0.96, brake=0.6, exit=0.6), a, [a, b, c, d])
    assert summ["level"] == "baja" and not any(x["level"] == "alta" for r in res for x in r["alerts"])


def test_meta_roundtrip_and_f1_validity():
    d = tempfile.mkdtemp(); l = _mk(1, {"tyre": "Soft", "weather": "0"})
    p = core.save_lap(d, l); assert core.load_lap(p).meta == {"tyre": "Soft", "weather": "0"}
    st = sources.F1State(); s0 = sim.sim_lap(0)[0][100]
    st.update(sim.f1_session()); st.update(sim.f1_lap(s0, 1, 0)); x = st.update(sim.f1_tel(s0))
    assert x and x["valid"] and "weather" in x["meta"]


def test_causal_rules_and_unknowns():
    from lapcoach import confidence as C
    dv = {"brk": 20.0, "thr": 25.0, "vmin": -3.0, "peak": 0.2, "trail": 0.0, "corr": 3, "t": 200.0, "te": -40.0, "tx": 240.0, "ve": -4.0,
          "rel": 0.2, "thr_rate": 0.0, "corx": 0, "corn": 0, "steer_x": 0.0, "_rel_a": 0.3, "_rel_b": 0.1, "_tr_a": 0.1, "_tr_b": 0.1}
    sg = {k: 0.0 for k in ("brk", "thr", "vmin", "peak", "trail", "corr", "t", "te", "tx", "ve", "rel", "thr_rate", "corx", "corn", "steer_x")}
    fl = dict(C.FLOORS)
    d = C.diagnose(dv, sg, fl, 3.0, True)
    assert d and d["code"] == "under"
    dv2 = dict(dv, brk=0.0, thr=0.0, vmin=0.0, peak=0.0)
    d2 = C.diagnose(dv2, sg, fl, 3.0, True)
    assert d2 is None or "insuficiente" in str(d2["verdict"]).lower()
    ex = C.extras(dv, sg, 3.0, 200.0, 30.0, 6, True, True, True)
    rel = [x for x in ex if x["code"] == "release"][0]
    assert rel["level"] != "baja"
    dv3 = dict(dv, tx=0.0, ve=0.0, rel=0.0, _rel_a=0.1, thr_rate=0.2, _tr_a=0.3, _tr_b=0.1)
    ex3 = C.extras(dv3, sg, 3.0, 200.0, 30.0, 6, True, True, True)
    ov = [x for x in ex3 if x["code"] == "oversteer"][0]
    assert ov["level"] == "baja"   # sin volante ni perdida de salida: senal insuficiente
    ex4 = C.extras(dict(dv3, corx=4), sg, 3.0, 200.0, 30.0, 6, True, False, True)
    assert all(x["level"] != "alta" for x in ex4)
    laps = [_mk(30 + i, grip=0.99, brake=1.3, exit=0.75) for i in range(6)]
    res, summ = C.assess(laps[-1], _mk(1), laps, ref_external=True)
    assert "chains" in summ and all("extras" in r for r in res)
    assert all(x["level"] != "alta" for r in res for x in r["extras"] if x["code"] in ("os_induced", "us_induced"))


def _with_gear_and_loss(samples, pos0, pos1, dgear, add_ms_after):
    """Misma vuelta con la marcha cambiada en un tramo y tiempo anadido desde ahi."""
    out = []
    for s in samples:
        s = list(s)
        if pos0 <= s[0] <= pos1:
            s[6] = s[6] + dgear
        if s[0] >= pos0:
            s[1] = s[1] + add_ms_after
        out.append(tuple(s))
    return out


def test_gear_alert():
    from lapcoach import confidence
    L = sim.TRACK_LEN
    ref_s, rms = sim.sim_lap(seed=1, **GOOD)
    ref = core.Lap("DEMO", "c", "t", L, rms, ref_s)
    pool = []
    for i in range(5):
        s, ms = sim.sim_lap(seed=i + 3, **GOOD)
        pool.append(core.Lap("DEMO", "c", "t", L, ms, s))
    # elige una curva de la referencia y pon una marcha mas larga en ella, perdiendo 250 ms
    rb = core.resample(ref)
    c = core.find_corners(rb)[2]
    ap = rb["pos"][c["apex"]]
    bad_s = _with_gear_and_loss(list(ref_s), ap - 0.006, ap + 0.006, 1, 600)
    bad = core.Lap("DEMO", "c", "t", L, rms + 600, bad_s)
    conf, _ = confidence.assess(bad, ref, pool + [bad], L)
    causes = [a["cause"] for row in conf for a in row["alerts"]]
    assert "gear_long" in causes, causes
    row = next(r for r in conf for a in r["alerts"] if a["cause"] == "gear_long")
    a = next(a for a in row["alerts"] if a["cause"] == "gear_long")
    assert "marcha" in a["text"] and "vs" in a["text"], a["text"]
    # la referencia contra si misma: sin aviso de marcha
    conf2, _ = confidence.assess(ref, ref, pool, L)
    causes2 = [a["cause"] for row in conf2 for a in row["alerts"]]
    assert "gear_long" not in causes2 and "gear_short" not in causes2, causes2
    # zonas traen la marcha en el vertice
    z = core.corner_zones(bad, ref, L)
    assert any(k["gear"][0] != k["gear"][1] for k in z), [k["gear"] for k in z]


def test_ac_stale_clock_and_existing_csv():
    from pathlib import Path
    from lapcoach import confidence
    raw, ms = sim.sim_lap(seed=99)
    duration = 143984
    samples = [(r[0], round(r[1] * 143853 / raw[-1][1]), *r[2:]) for r in raw[::3]]
    samples.append((1.0, 143853, *raw[-1][2:]))
    # El contador sube en meta, pero la primera lectura conserva el reloj anterior.
    stale = (0.0, 143874, *samples[0][2:])
    read = lambda r, num, last: sources.parse_ac(*sim.ac_buffers(r, num, last, car="bmw_z3", track="portimao"))
    rec = core.LapRecorder("AssettoCorsa", "bmw_z3", "portimao", 4595)
    def feed(p):
        return rec.feed(p["lap_num"], p["pos"], p["t_ms"], p["speed"], p["thr"], p["brk"],
                        p["steer"], p["gear"], p["valid"], p["last_lap_ms"], p["x"], p["y"], p["meta"])
    feed(read(samples[0], 0, 0))
    feed(read(stale, 1, 143874))
    for r in samples:
        feed(read(r, 1, 143874))
    lap = feed(read(samples[0], 2, duration))
    assert lap and lap.lap_time_ms == duration
    assert lap.samples[0][:2] == (0.0, 143874) and lap.samples[-1][:2] == (1.0, 143853)
    assert lap.samples[-1][1] - lap.samples[0][1] == -21  # la firma del fallo antiguo
    with tempfile.TemporaryDirectory() as d:
        path = Path(core.save_lap(d, lap, when=1)); original = path.read_bytes()
        rel = os.path.relpath(path, d)
        first = dashboard.lap_payload(d, rel, "ideal")
        assert first["lap_ms"] == duration and first["ref_ms"] is first["ideal_ms"] is first["sectors"] is first["delta_ms"] is None
        assert first["map"] and max(first["you"]["speed"]) > 0 and first["zones"] == []
        alternate = core.Lap(lap.game, lap.car, lap.track, 4595, 144984, [(r[0], r[1]*1.007, *r[2:]) for r in samples])
        core.save_lap(d, alternate, when=150)
        p = dashboard.lap_payload(d, rel, "ideal")
        assert p["ref_ms"] == 144984 and p["delta_ms"][0] == 0 and p["delta_ms"][-1] == -1000
        assert p["ideal_ms"] > 0 and p["sectors"] is None
        assert path.read_bytes() == original
        # El contador puede no cambiar en una pasada descartada y dejar dos pasadas en el CSV.
        merged = core.Lap(lap.game, lap.car, lap.track, 4595, 141000, samples + samples)
        merged_rel = os.path.relpath(core.save_lap(d, merged, when=300), d)
        out = dashboard.lap_payload(d, merged_rel, "best")
        assert out["lap_ms"] == 141000 and out["ref_ms"] is None and out["delta_ms"] is None
        assert not core.reference_ok(merged) and merged not in confidence.clean_laps([lap, merged], lap)
        assert core.best_lap(d, lap.game, lap.track, lap.car).lap_time_ms == duration


def test_recorded_map_and_layouts():
    from pathlib import Path
    samples, ms = sim.sim_lap()
    with tempfile.TemporaryDirectory() as d:
        ref = core.Lap("AssettoCorsa", "c", "portimao", sim.TRACK_LEN, ms, samples)
        core.save_lap(d, ref, when=1)
        blank = core.Lap("AssettoCorsa", "c", "portimao", sim.TRACK_LEN, ms,
                         [(*r[:7], 0, 0) for r in samples])
        path = Path(core.save_lap(d, blank, when=2)); old_bytes = path.read_bytes()
        p = dashboard.lap_payload(d, os.path.relpath(path, d), "best")
        assert p["ref_ms"] == ms and p["zones"] and p["map"] is None
        p = dashboard.lap_payload(d, os.path.relpath(core.save_lap(d, ref, when=3), d), "best")
        assert p["map"] and p["map_note"] and p["layout"] == ""
        fresh = core.Lap("AssettoCorsa", "c", "portimao", sim.TRACK_LEN, ms, samples, meta={"layout": "gp", "coord_source": "ac_xz"})
        key = os.path.relpath(core.save_lap(d, fresh, when=4), d)
        assert core.load_lap(os.path.join(d, key)).meta["layout"] == "gp"
        p = dashboard.lap_payload(d, key, "best")
        assert p["map"] and p["map_note"] == "" and p["layout"] == "gp" and p["ref_ms"] is None
        assert path.read_bytes() == old_bytes
        off = list(samples); off[len(off)//2] = (*off[len(off)//2][:7], 1000000, -1000000)
        assert core.recorded_trace(core.Lap(ref.game, ref.car, ref.track, ref.track_len_m, ms, off), [0, 1]) is None


def test_ac_readonly_mapping_and_retry():
    from types import SimpleNamespace
    raw, _ = sim.sim_lap()
    buffers = sim.ac_buffers(raw[300], 1, 0, track_layout="gp")
    class Kernel:
        def __init__(self):
            self.pages = {}; self.handles = {}; self.views = {}; self.events = []
            self.fail_copy = False

        def OpenFileMappingW(self, access, inherit, name):
            assert access == 4 and inherit is False and name.startswith("Local\\")
            self.events.append(("open", name))
            if name not in self.pages:
                return 0
            h = len(self.events)
            self.handles[h] = name
            return h

        def MapViewOfFile(self, h, access, high, low, count):
            assert access == 4 and high == low == 0
            self.events.append(("map", count))
            data = self.pages[self.handles[h]]
            if count > len(data):
                return 0
            v = len(self.events); self.views[v] = data[:count]
            return v

        def UnmapViewOfFile(self, v):
            self.events.append(("unmap", v)); del self.views[v]
            return True

        def CloseHandle(self, h):
            self.events.append(("close", h)); del self.handles[h]
            return True

        def copy(self, v, count):
            assert len(self.views[v]) == count
            if self.fail_copy:
                raise OSError("copy failed")
            return self.views[v]

    k = Kernel(); api = (k, k.copy, lambda: OSError("unavailable"))
    names = ["Local\\" + tag for _, tag, _ in sources.AC_PAGES]
    waits, msgs = [], []
    gen = sources.ac_samples(say=msgs.append, api=api, clock=SimpleNamespace(sleep=waits.append, monotonic=lambda: sum(waits)))
    assert next(gen) is None and not k.pages and not k.handles and not k.views
    assert k.events == [("open", names[0])]
    k.pages[names[0]] = buffers[0]
    assert next(gen) is None and not k.handles and not k.views and waits == [2]
    assert len(msgs) == 1
    k.pages.update(zip(names, buffers))
    k.pages[names[-1]] = buffers[-1][:200]
    assert next(gen)["car"] == "ks_ferrari_488_gt3" and waits == [2, 2]
    assert not k.handles and not k.views and ("map", 590) in k.events and ("map", 200) in k.events
    k.pages[names[-1]] = buffers[-1]
    assert next(gen)["meta"]["layout"] == "gp"
    k.pages[names[-1]] = bytes(100)
    assert next(gen) is None and not k.handles and not k.views
    k.fail_copy = True
    try:
        sources.read_ac_once(api)
    except OSError as e:
        assert str(e) == "copy failed"
    else:
        raise AssertionError("expected failed copy")
    assert not k.handles and not k.views
    gen.close()


def f125_fixture(pid, frame, session=123, player=21, distance=0, lap=1, elapsed=0, last=0, invalid=0, pit=0):
    # Paquetes completos construidos con posiciones y largos del formato 2025.
    lengths = {0:1349, 1:753, 2:1285, 6:1352}
    b = bytearray(lengths[pid]); struct.pack_into("<HBBBBBQfIIBB", b, 0, 2025, 25, 1, 0, 1, pid, session, frame/20, frame, frame, player, 255)
    if pid == 1:
        struct.pack_into("<BbbBHbb", b, 29, 2, 31, 22, 12, 5000, 10, 13)
    if pid == 0:
        struct.pack_into("<fff", b, 29 + player*60, 125.5, 9, -170.25)
    if pid == 2:
        at = 29 + player*57
        struct.pack_into("<II", b, at, last, elapsed)
        struct.pack_into("<f", b, at+20, distance)
        b[at+33] = lap; b[at+34] = pit; b[at+37] = invalid
    if pid == 6:
        struct.pack_into("<HfffBb", b, 29 + player*60, 213, .75, -.25, .125, 0, 5)
    return b


def test_f125_native_offsets_and_session():
    packets = [f125_fixture(0, 1), f125_fixture(1, 1), f125_fixture(2, 1, distance=2500, elapsed=40000, last=80000, invalid=1), f125_fixture(6, 1)]
    assert list(map(len, packets)) == [1349, 753, 1285, 1352]
    st = sources.F1State(2025)
    for p in packets[:-1]: assert st.update(p) is None
    assert st.update(packets[-1][:-1]) is None
    x = st.update(packets[-1]); assert x
    assert (x["lap_num"], x["pos"], x["t_ms"], x["last_lap_ms"], x["speed"], x["gear"], x["valid"]) == (1,.5,40000,80000,213.,5,False)
    assert (x["thr"],x["steer"],x["brk"],x["x"],x["y"],x["track"]) == (.75,-.25,.125,125.5,-170.25,"pista_13")
    assert x["meta"] == {"weather":2,"track_temp":31}
    st.update(f125_fixture(2, 2, pit=1)); assert not st.update(f125_fixture(6, 2))["valid"]
    assert st.update(sim.f1_session()) is None and st.bad_format == 2026
    other = sources.F1State(); assert other.update(packets[1]) is None and other.bad_format == 2025
    assert st.update(f125_fixture(6, 3, session=456)) is None
    st.update(f125_fixture(1, 4, session=456)); assert st.update(f125_fixture(6, 5, session=456)) is None
    st.update(f125_fixture(2, 6, session=456)); assert st.update(f125_fixture(6, 7, session=456))["x"] == 0


def test_f125_udp_saves_separately():
    with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
        stop = threading.Event(); got = []
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0)); port = probe.getsockname()[1]
        def finish(lap, path):
            got.append((lap,path))
        runner = threading.Thread(target=live.run_live, args=("f125", d, finish, port, stop), daemon=True)
        runner.start()
        try:
            time.sleep(.15); dst = ("127.0.0.1", port)
            tx.sendto(f125_fixture(1,0), dst)
            for lap in range(1,4):
                for i in range(100):
                    for pid in (0,2,6):
                        tx.sendto(f125_fixture(pid,lap*100+i,distance=i*50,lap=lap,elapsed=i*800,last=80000,invalid=int(lap==3)),dst)
                    if i%10==0: time.sleep(.003)
            for pid in (2,6): tx.sendto(f125_fixture(pid, 400, lap=4,last=80000),dst)
            deadline=time.monotonic()+2
            while len(got)<2 and time.monotonic()<deadline: time.sleep(.02)
            assert len(got)==2 and got[0][1] != got[1][1]
            assert [l.valid for l,_ in got]==[True,False]
            for lap,path in got:
                assert lap.game=="F1_25" and os.path.relpath(path,d).split(os.sep)[0]=="F1_25"
                loaded=core.load_lap(path); assert loaded.samples[0][6:]==(5.,125.5,-170.25) and loaded.valid==lap.valid
            assert core.best_lap(d,"F1_26","pista_13","coche") is None
        finally:
            stop.set(); runner.join(2)
        assert not runner.is_alive()


def shortcut_fixture():
    from dataclasses import replace
    from lapcoach import routes
    raw, ms = sim.sim_lap(noise=0)
    seed = core.Lap('AssettoCorsa', 'coche_demo', 'prueba_simulada', sim.TRACK_LEN, ms, raw)
    cx = core.reference_corners(seed)[2]['apex']/(core.N-1)
    half = 10/len(routes._route(seed))
    low, high = cx-half, cx+half
    ps = [r[0] for r in raw]
    endpoints = [tuple(core._interp(ps, [r[i] for r in raw], f) for i in (7,8)) for f in (low, high)]
    def variant(factor, shifts):
        sr = []
        for p,t,v,th,br,st,g,x,y in raw:
            t -= sum(s*min(1,max(0,(p-a)/(b-a))) for a,b,s in shifts)
            if low < p < high and factor:
                points = zip((x,y), *endpoints)
                x,y = [z+factor*(a+(p-low)/(high-low)*(b-a)-z) for z,a,b in points]
                if factor == 1:  # el atajo ya no frena como las vueltas completas
                    v,br,th = v+40,0,1
            sr.append((p,t,v,th,br,st,g,x,y))
        return replace(seed, samples=sr, lap_time_ms=ms-sum(s for a,b,s in shifts))
    normal = variant(0, [])
    normal2 = variant(0, [(.45,.6,300)])
    minor = variant(.12, [(low,high,450)])
    shortcut = variant(1, [(.352,.432,5000),(.12,.2,850)])
    return normal, normal2, minor, shortcut


def test_segment_shortcut_filter():
    from dataclasses import replace
    from pathlib import Path
    from lapcoach import routes, confidence
    normal, normal2, minor, shortcut = shortcut_fixture()
    ls = [normal, normal2, minor, shortcut]
    cp = routes.Comparison(ls)
    assert cp.profile(shortcut)[0] == 3 and cp.spans(shortcut)
    assert not cp.spans(normal) and not cp.spans(normal2) and not cp.spans(minor)
    assert not routes.Comparison([normal,shortcut]).spans(shortcut)  # no adivinar por un par
    assert cp.preferred(ls) is minor
    assert core.reference_ok(shortcut) and shortcut.valid
    ideal_clean = core.build_ideal(ls[:-1]); ideal = core.build_ideal(ls)
    assert ideal._ideal_excluded == 1 and not ideal._ideal_unverified
    assert abs(ideal.lap_time_ms - (ideal_clean.lap_time_ms - 850)) <= 1, (ideal.lap_time_ms, ideal_clean.lap_time_ms)
    assert ideal.lap_time_ms > shortcut.lap_time_ms + 4000
    assert ideal_clean.lap_time_ms < normal2.lap_time_ms - 400  # no descarta la linea mas rapida de excursion pequeña
    for a,b in ((shortcut,minor),(minor,shortcut)):
        report,summary = confidence.assess(a,b,ls,comparison=cp)
        checked = [z for z in report if z['status']=='trazada_no_comparable']
        assert checked and any(abs(z['lost_ms'])>4000 for z in checked)
        ids = {z['corner'] for z in checked}
        assert all(not z['alerts'] and not z['diag'] and not z['extras'] for z in checked)
        assert not any(c['from'] in ids or c['to'] in ids for c in summary['chains'])
    legacy = replace(shortcut, samples=[r[:7] for r in shortcut.samples])
    with tempfile.TemporaryDirectory() as d:
        keys = [core.save_lap(d,l,when=100+i) for i,l in enumerate(ls+[legacy])]
        files = {l:Path(l).read_bytes() for l in keys}
        chart = lambda i,mode: dashboard.lap_payload(d,os.path.relpath(keys[i],d),mode)
        good, cut, old = chart(0,'ideal'), chart(3,'ideal'),chart(4,'best')
        assert good['ref_ms'] == ideal.lap_time_ms and 'excluidos' in good['geo_note'] and not good['suspect']
        assert cut['suspect'] and cut['delta_ms'][-1] == cut['lap_ms']-cut['ref_ms']
        assert cut['lap_ms'] == shortcut.lap_time_ms and any(z['status']=='trazada_no_comparable' for z in cut['zones'])
        assert old['map'] is None and not old['suspect'] and 'Sin trazadas suficientes' in old['geo_note']
        assert all(Path(l).read_bytes()==files[l] for l in keys)


def test_consistency_map():
    from dataclasses import replace
    from lapcoach import consistency
    assert consistency.summarize([4000, 4005])== {'n': 2}
    assert consistency.summarize([4000, 4008, 4290])['hits'] == 2
    assert consistency.summarize([4000, 4200, 4300])['hits'] == 1
    assert consistency.summarize([4000, 4005, 4200, 4250])['hits'] == 2
    normal, normal2, minor, shortcut = shortcut_fixture()
    old = replace(shortcut, samples=[r[:7] for r in shortcut.samples])
    other = replace(normal2, meta={'layout':'otro'})
    invalid = replace(normal2, valid=False)
    with tempfile.TemporaryDirectory() as d:
        files = [core.save_lap(d,l,when=100+i) for i,l in enumerate(
            [normal, normal2, minor, shortcut, old, other, invalid, minor])]
        load = lambda i,mode: dashboard.lap_payload(d, os.path.relpath(files[i],d), mode)
        a, b, c = [load(0,mode) for mode in ('ideal','best','imported')]
        assert not c['consistency']['zones']
        for payload in (a,b):
            assert [z['corner'] for z in payload['consistency']['zones']] == [z['corner'] for z in payload['zones']]
        z = a['consistency']['zones'][2]
        assert z['n'] == 3 and z['gap'] > 100 and z['gap'] < 1000 and z['hits']==1, z
        assert any(z['n']==4 for z in a['consistency']['zones'])
        assert load(4,'ideal')['map'] is None and load(4,'ideal')['consistency']['n']==a['consistency']['n']
        assert not load(5,'ideal')['consistency']['zones']
        assert load(3,'ideal')['suspect']


if __name__ == "__main__":
    for f in (test_struct_sizes, test_sim_is_realistic, test_detects_known_errors, test_ideal_not_slower_than_best,
              test_ac_parser_and_recorder, test_ac_layouts_and_steer, test_export_html, test_f1_udp_end_to_end, test_dashboard_api,
              test_no_false_alarms_on_normal_variation, test_real_habit_is_flagged_with_reasons,
              test_brake_alerts_need_entry_loss, test_lap_menu_persists_across_sessions, test_context_and_invalid_laps_excluded, test_meta_roundtrip_and_f1_validity, test_causal_rules_and_unknowns,
              test_live_notes, test_gear_alert, test_ac_stale_clock_and_existing_csv, test_recorded_map_and_layouts, test_ac_readonly_mapping_and_retry, test_f125_native_offsets_and_session, test_f125_udp_saves_separately, test_segment_shortcut_filter, test_consistency_map):
        f(); print(f.__name__, "ok")
