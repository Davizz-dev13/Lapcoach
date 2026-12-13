"""Comprobaciones para saber por que no llegan datos, con mensajes claros."""
import os, socket, struct, sys, time
from . import sources


def run(what, data_dir, udp_port=20777, seconds=8):
    ok = True
    print("Python %s en %s" % (sys.version.split()[0], sys.platform))
    if sys.version_info < (3, 8):
        print("  PROBLEMA: hace falta Python 3.8 o superior."); ok = False
    try:
        os.makedirs(data_dir, exist_ok=True)
        t = os.path.join(data_dir, ".w"); open(t, "w").close(); os.remove(t)
        print("Carpeta de vueltas: %s (se puede escribir)" % data_dir)
    except Exception as e:
        print("  PROBLEMA: no puedo escribir en %s (%s)" % (data_dir, e)); ok = False
    if what in ("ac", "all"):
        ok &= _ac(seconds)
    if what in ("f1", "f125", "all"):
        ok &= _f1(udp_port, seconds, sources.F1_COMMANDS.get(what))
    print("\nTodo bien." if ok else "\nHay problemas, mira los mensajes de arriba.")
    return ok


def _ac(seconds):
    print("\n[Assetto Corsa]")
    if sys.platform != "win32":
        print("  Assetto Corsa solo expone su memoria compartida en Windows."); return False
    api = sources._ac_windows_api()
    live = False; t0 = time.time(); last = None
    while time.time() - t0 < seconds:
        try:
            s = sources.read_ac_once(api)
        except OSError as e:
            print("  No puedo leer la memoria existente de AC (%s). Abre el juego y entra en pista." % e)
            return False
        if s:
            live = True; last = s
        time.sleep(0.1)
    if not live:
        print("  AC esta abierto pero no estas en pista en vivo (menu, pausa o replay). Entra en pista y repite."); return False
    print("  Coche: %s | Circuito: %s" % (last["car"] or "?", last["track"] or "?"))
    print("  Variante: %s" % (last["meta"].get("layout") or "sin registrar"))
    print("  Velocidad %.0f km/h, gas %.2f, freno %.2f, volante bruto %.2f, marcha %d" % (
        last["speed"], last["thr"], last["brk"], last["steer_raw"], last["gear"]))
    print("  Posicion en pista %.3f, vuelta %d, coordenadas (%.1f, %.1f)" % (last["pos"], last["lap_num"], last["x"], last["y"]))
    if not (0.0 <= last["pos"] <= 1.0):
        print("  AVISO: la posicion en pista no esta entre 0 y 1; el campo no coincide con lo esperado."); return False
    if last["x"] == 0.0 and last["y"] == 0.0:
        print("  AVISO: coordenadas a cero; el mapa del circuito saldra vacio (las graficas funcionan igual).")
    return True


def _f1(port, seconds, packet_format=None):
    print("\n[F1 UDP, puerto %d]" % port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", port))
    except OSError as e:
        print("  PROBLEMA: no puedo abrir el puerto %d (%s). Puede que otra app de telemetria ya lo use." % (port, e)); return False
    sock.settimeout(1.0)
    by_format = {}; t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue
        p = sources.parse_f1_packet(data)
        if p:
            fmt = p[1]["format"]
            counts = by_format.setdefault(fmt, {})
            if fmt != 2025 or p[0] not in sources.F1_25_LENGTHS or len(data) == sources.F1_25_LENGTHS[p[0]]:
                counts[p[0]] = counts.get(p[0], 0) + 1
    if not by_format:
        print("  PROBLEMA: no llega ningun paquete en %d s. En el juego: Ajustes > Telemetria > UDP activado, IP 127.0.0.1 "
              "(o la IP de este PC si juegas en consola), puerto %d, y estar en pista." % (seconds, port)); return False
    names = {0: "Motion", 1: "Session", 2: "LapData", 6: "CarTelemetry"}
    accepted = [packet_format] if packet_format else sorted(sources.F1_FORMATS)
    match = next((fmt for fmt in accepted if fmt in by_format), None)
    print("  Formato UDP recibido: %s | aceptado: %s" % (sorted(by_format), accepted))
    if match is None:
        print("  PROBLEMA: cambia el formato UDP en el juego."); return False
    counts = by_format[match]
    print("  Paquetes recibidos: " + ", ".join("%s=%d" % (names.get(k, k), v) for k, v in sorted(counts.items())))
    missing = [n for k, n in names.items() if k not in counts]
    if missing:
        print("  AVISO: faltan paquetes %s; sin ellos no se graba bien. Sube la frecuencia o activa todos los datos." % missing)
        return False
    return True
