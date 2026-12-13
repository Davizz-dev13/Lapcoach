"""Bucle en vivo: lee un juego, graba vueltas, guarda y avisa al terminar cada una."""
import threading, time
from . import core, sources, routes


NOTES = {
    "skip": "Vuelta de salida descartada. La siguiente se guarda al cruzar meta.",
    "notime": "Vuelta cerrada pero el juego no dio su tiempo; no se guarda.",
    "nocov": "Vuelta cerrada pero con la telemetria incompleta; no se guarda. Si se repite, abre 5_diagnostico.bat.",
}


def run_live(game, data_dir, on_lap=None, port=20777, stop=None):
    rec = None
    session = time.strftime("%Y%m%d_%H%M%S"); counts = {}
    fmt = sources.F1_COMMANDS.get(game)
    gen = sources.f1_samples(port, packet_format=fmt) if fmt else sources.ac_samples()
    name = "F1_%02d" % (fmt % 100) if fmt else "AssettoCorsa"
    previous = None
    t_prog = time.time()
    for s in gen:
        if stop is not None and stop.is_set():
            return
        if s is None:
            continue
        identity = (s.get("car", "coche"), s.get("track", "circuito"), (s.get("meta") or {}).get("layout", ""), s.get("stream"))
        if identity != previous:
            previous = identity
            rec = core.LapRecorder(name, s.get("car", "coche"), s.get("track", "circuito"))
        if s.get("track_len"):
            rec.track_len_m = s["track_len"]
        lap = rec.feed(s["lap_num"], s["pos"], s["t_ms"], s["speed"], s["thr"], s["brk"], s["steer"],
                       s["gear"], s["valid"], s["last_lap_ms"], s.get("x", 0.0), s.get("y", 0.0), s.get("meta"))
        if rec.note:
            print(NOTES[rec.note]); rec.note = None
        if lap:
            k = core.lap_key(lap); counts[k] = counts.get(k, 0) + 1
            lap.meta.update({"session": session, "lap": counts[k]})
            handle_lap(lap, data_dir, on_lap)
        elif rec.cur and time.time() - t_prog > 15:
            t_prog = time.time()
            print("Grabando vuelta %d: %.1f km. Se guarda al cruzar meta." % (rec.cur_num, rec.dist / 1000.0))


def handle_lap(lap, data_dir, on_lap=None):
    history = [l for l in core.load_history(data_dir, lap.game, lap.track, lap.car) if core.track_key(l) == core.track_key(lap)]
    refs = [l for l in history if core.reference_ok(l)]
    ref = routes.Comparison(refs + ([lap] if core.reference_ok(lap) else [])).preferred(refs) if refs else None
    path = core.save_lap(data_dir, lap) if core.coverage_ok(lap) else None
    txt = None
    if ref is None:
        txt = "Vuelta guardada (%s). Aun no hay otra vuelta utilizable para comparar." % core.fmt_ms(lap.lap_time_ms)
    elif core.timing_samples(lap) is None:
        txt = "Vuelta guardada (%s), sin cronometro coherente para compararla." % core.fmt_ms(lap.lap_time_ms)
    else:
        txt = core.report(lap, ref, history=history)
    print("\n" + txt)
    if not lap.valid:
        print("(vuelta invalida: se guarda para revisarla, pero no cuenta como referencia)")
    if on_lap:
        on_lap(lap, path)
