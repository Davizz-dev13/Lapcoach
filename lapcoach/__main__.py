import argparse, os, shutil, sys, threading, webbrowser
from . import core, dashboard, live, sources


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lapcoach", description="Analizador de vueltas para Assetto Corsa, F1 25 y F1 26")
    ap.add_argument("--data", default=os.path.join(os.path.expanduser("~"), "lapcoach_data"),
                    help="carpeta donde se guardan las vueltas")
    ap.add_argument("--port", type=int, default=8765)
    sub = ap.add_subparsers(dest="cmd", required=True)
    lv = sub.add_parser("live", help="engancharse a un juego y grabar vueltas"); lv.add_argument("game", choices=["ac", "f1", "f125"])
    lv.add_argument("--udp-port", type=int, default=20777)
    sub.add_parser("dashboard", help="abrir el dashboard con las vueltas guardadas")
    im = sub.add_parser("import", help="importar un CSV de vuelta como referencia"); im.add_argument("file")
    dm = sub.add_parser("demo", help="generar vueltas simuladas y abrir el dashboard"); dm.add_argument("--no-browser", action="store_true")
    dc = sub.add_parser("doctor", help="comprobar por que no llegan datos"); dc.add_argument("game", nargs="?", default="all", choices=["ac", "f1", "f125", "all"])
    ex = sub.add_parser("export", help="guardar el dashboard como un .html que se abre con doble clic"); ex.add_argument("file", nargs="?", default="dashboard.html")
    ex.add_argument("--demo", action="store_true", help="usar vueltas simuladas")
    a = ap.parse_args(argv)
    os.makedirs(a.data, exist_ok=True)
    if a.cmd == "doctor":
        from . import doctor
        sys.exit(0 if doctor.run(a.game, a.data) else 1)
    if a.cmd == "import":
        d = os.path.join(a.data, "refs"); os.makedirs(d, exist_ok=True)
        core.load_lap(a.file)  # valida
        shutil.copy(a.file, d); print("Referencia importada en", d); return
    if a.cmd == "demo" or (a.cmd == "export" and a.demo):
        from . import sim
        import shutil as _sh
        a.data = os.path.join(a.data, "demo"); _sh.rmtree(a.data, ignore_errors=True); os.makedirs(a.data, exist_ok=True)
        import time
        now = time.time()
        plan = [  # (circuito, instante de la sesion, [(grip, freno, salida)])
            ("circuito_demo", now - 2 * 86400, [(0.998, 0.93, 0.78), (0.997, 0.92, 0.80), (0.996, 0.94, 0.77), (0.985, 0.8, 0.7)]),
            ("circuito_demo", now - 3600, [(1.0, 0.97, 0.97), (0.985, 0.85, 0.70), (0.986, 0.84, 0.72), (0.984, 0.86, 0.69),
                                           (0.985, 0.85, 0.73), (0.986, 0.83, 0.71), (0.985, 0.85, 0.70), (0.965, 0.62, 0.6)]),
            ("otro_circuito_demo", now - 86400, [(0.99, 0.9, 0.85), (0.99, 0.91, 0.84), (0.985, 0.88, 0.86), (0.992, 0.9, 0.83)]),
        ]
        seed = 1
        for track, t0, specs in plan:
            for k, (gr, bk, ex) in enumerate(specs):
                s, ms = sim.sim_lap(seed=seed, grip=gr, brake=bk, exit=ex); seed += 1
                lap = core.Lap("DEMO", "coche_demo", track, sim.TRACK_LEN, ms, s, meta={"session": time.strftime("%Y%m%d_%H%M%S", time.localtime(t0)), "lap": k + 1})
                core.save_lap(a.data, lap, when=t0 + k * 95)
        s, ms = sim.sim_lap(seed=99, grip=1.0, brake=1.0, exit=1.0)
        os.makedirs(os.path.join(a.data, "refs"), exist_ok=True)
        import tempfile
        pth = core.save_lap(tempfile.mkdtemp(), core.Lap("DEMO", "coche_demo", "circuito_demo", sim.TRACK_LEN, ms, s))
        shutil.copy(pth, os.path.join(a.data, "refs"))
    if a.cmd == "export":
        n = dashboard.export_html(a.data, a.file)
        print("Guardado %s (%.1f MB). Abrelo con doble clic." % (a.file, n / 1e6)); return
    try:
        srv = dashboard.serve(a.data, a.port)
    except OSError:
        raise SystemExit("El puerto %d esta ocupado (quiza ya hay un Lapcoach abierto). Cierra la otra ventana o usa --port 8766." % a.port)
    url = "http://127.0.0.1:%d/" % a.port
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    print("Dashboard:", url)
    try:
        if not getattr(a, "no_browser", False):
            webbrowser.open(url)
    except Exception:
        pass
    if a.cmd == "live":
        print("Esperando datos de", "F1 %d (UDP %d)" % (sources.F1_COMMANDS[a.game] % 100, a.udp_port) if a.game in sources.F1_COMMANDS else "Assetto Corsa (memoria compartida)",
              "... Ctrl+C para salir")
        try:
            live.run_live(a.game, a.data, port=a.udp_port)
        except KeyboardInterrupt:
            pass
    else:
        try:
            t.join()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
