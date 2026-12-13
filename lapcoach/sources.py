"""Lectores de telemetria: F1 25 / F1 26 (UDP) y Assetto Corsa (memoria compartida de Windows)."""
import re, socket, struct, sys

# ------------------------------------------------------------------ F1 UDP
# Formato UDP de F1 26 (packetFormat 2026). Little endian, empaquetado.
HDR = struct.Struct("<HBBBBBQfIIBB")          # 29 bytes
assert HDR.size == 29
LAP_SZ, TEL_SZ, N_CARS = 57, 59, 24
# LapData: lastLap u32, curLap u32, s1ms u16, s1min u8, s2ms u16, s2min u8, dFrontMs u16, dFrontMin u8,
# dLeaderMs u16, dLeaderMin u8, lapDist f, totalDist f, scDelta f, pos, lapNum, pitStatus, numPit,
# sector, curLapInvalid (indice 18), ... (resto no usado)
LAP = struct.Struct("<IIHBHBHBHBfffBBBBBBB")
# CarTelemetry: speed u16, throttle f, steer f, brake f, clutch u8, gear i8, rpm u16, drs u8, revPct u8, revBits u16
TEL = struct.Struct("<HfffBbHBBH")
SES_TRACKLEN = struct.Struct("<BbbBHBb")      # weather,trackTemp,airTemp,totalLaps,trackLength,sessionType,trackId
PID_MOTION, PID_SESSION, PID_LAP, PID_TEL = 0, 1, 2, 6
MOT_SZ = 54                                   # posicion x,y,z (float) + resto del bloque de movimiento
MOT = struct.Struct("<fff")
PACKET_FORMAT = 2026
F1_FORMATS = {2025: (22, 57, 60, 60), 2026: (N_CARS, LAP_SZ, TEL_SZ, MOT_SZ)}
F1_25_LENGTHS = {PID_MOTION: 1349, PID_SESSION: 753, PID_LAP: 1285, PID_TEL: 1352}
F1_COMMANDS = {"f125": 2025, "f1": 2026}


def parse_f1_packet(data):
    """Devuelve (packet_id, header_dict, payload) o None si no es un paquete valido."""
    if len(data) < HDR.size:
        return None
    f = HDR.unpack_from(data, 0)
    h = dict(format=f[0], year=f[1], pid=f[5], session=f[6], session_time=f[7], frame=f[8], player=f[10])
    return h["pid"], h, data


class F1State:
    """Junta paquetes Lap + Telemetry + Session del coche del jugador."""

    def __init__(self, packet_format=PACKET_FORMAT):
        self.packet_format = packet_format; self.stream = None
        self.track_len = 0.0; self.track_id = -1; self.lap = None; self.tel = None; self.bad_format = None
        self.xy = (0.0, 0.0); self.meta = {}

    def update(self, data):
        p = parse_f1_packet(data)
        if not p:
            return None
        pid, h, _ = p
        if h["format"] != self.packet_format:
            self.bad_format = h["format"]
            return None
        i = h["player"]
        cars, lap_size, tel_size, motion_size = F1_FORMATS[self.packet_format]
        if i >= cars:
            return None
        if self.packet_format == 2025:
            expected = F1_25_LENGTHS.get(pid)
            if expected is None or len(data) != expected:
                return None
            stream = h["session"], i
            if stream != self.stream:
                self.stream = stream
                self.track_len = 0.0; self.track_id = -1
                self.lap = self.tel = None; self.xy = (0.0, 0.0); self.meta = {}
        if pid == PID_MOTION and len(data) >= HDR.size + motion_size * (i + 1):
            m = MOT.unpack_from(data, HDR.size + motion_size * i)
            self.xy = (m[0], m[2])
        elif pid == PID_SESSION and len(data) >= HDR.size + SES_TRACKLEN.size:
            s = SES_TRACKLEN.unpack_from(data, HDR.size)
            self.track_len = float(s[4]); self.track_id = s[6]
            self.meta = {"weather": s[0], "track_temp": s[1]}
        elif pid == PID_LAP and len(data) >= HDR.size + lap_size * (i + 1):
            self.lap = LAP.unpack_from(data, HDR.size + lap_size * i)
        elif pid == PID_TEL and len(data) >= HDR.size + tel_size * (i + 1):
            self.tel = TEL.unpack_from(data, HDR.size + tel_size * i)
            return self.sample(h)
        return None

    def sample(self, h):
        if not self.lap or not self.tel or self.track_len <= 0:
            return None
        l, t = self.lap, self.tel
        return dict(stream=self.stream, lap_num=l[14], pos=l[10] / self.track_len, t_ms=l[1], speed=float(t[0]),
                    thr=t[1], brk=t[3], steer=t[2], gear=t[5], valid=(l[18] == 0 and l[15] == 0), last_lap_ms=l[0], meta=dict(self.meta),
                    car="coche", track="pista_%d" % self.track_id, track_len=self.track_len,
                    x=self.xy[0], y=self.xy[1])


def f1_samples(port=20777, host="0.0.0.0", packet_format=PACKET_FORMAT):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind((host, port)); sock.settimeout(1.0)
    import time
    st = F1State(packet_format); warned = False; t0 = time.time(); got_any = False; hinted = 0
    print("Escuchando UDP en el puerto %d..." % port)
    while True:
        try:
            data, _ = sock.recvfrom(2048)
            got_any = True
        except socket.timeout:
            if not got_any and time.time() - t0 > 15 * (hinted + 1):
                hinted += 1
                print("No llega ningun paquete de F1 %d al puerto %d. Revisa en el juego: Ajustes > Telemetria > "
                      "UDP activado, IP 127.0.0.1 (o la IP del PC si juegas en consola), puerto %d, y que estas en pista." % (packet_format % 100, port, port))
            yield None; continue
        s = st.update(data)
        if st.bad_format and not warned:
            print("Aviso: el juego manda packetFormat %s, esperaba %s. Selecciona el formato UDP %s en el juego." % (
                st.bad_format, packet_format, packet_format)); warned = True
        yield s


# ------------------------------------------------------------------ Assetto Corsa
# Desplazamientos de las paginas physics / graphics / static de Assetto Corsa.
PHYS = struct.Struct("<ifffiifff")            # packetId,gas,brake,fuel,gear,rpms,steerAngle,speedKmh,(velocidad x ignorada)
GRAPH_STATUS = 4
GR_COMPLETED, GR_ILAST, GR_NORMPOS, GR_COORD = 132, 144, 248, 252
GR_ICUR = 140
ST_CAR, ST_TRACK, ST_LAYOUT = 68, 134, 524                    # wchar[33] cada uno


def _wstr(buf, off, n=33):
    return bytes(buf[off:off + 2 * n]).decode("utf-16-le", "ignore").split("\x00")[0]


def parse_ac(phys, graph, static):
    """phys/graph/static: bytes de las tres paginas. Devuelve dict de muestra o None si no hay carrera en vivo."""
    status = struct.unpack_from("<i", graph, GRAPH_STATUS)[0]
    if status != 2:  # 2 = live
        return None
    _, gas, brake, _, gear, _, steer, speed = PHYS.unpack_from(phys, 0)[:8]
    completed = struct.unpack_from("<i", graph, GR_COMPLETED)[0]
    icur = struct.unpack_from("<i", graph, GR_ICUR)[0]
    ilast = struct.unpack_from("<i", graph, GR_ILAST)[0]
    pos = struct.unpack_from("<f", graph, GR_NORMPOS)[0]
    # Assetto Corsa original: X, Y (altura), Z. No es la tabla de ACC.
    layout = _wstr(static, ST_LAYOUT) if len(static) >= ST_LAYOUT + 66 else ""
    meta = {"coord_source": "ac_xz"}
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,33}", layout):
        meta["layout"] = layout
    in_pit = struct.unpack_from("<i", graph, 160)[0]
    tyre = _wstr(graph, 176)
    cx, _, cz = struct.unpack_from("<fff", graph, GR_COORD)
    return dict(lap_num=completed, pos=pos, t_ms=icur, speed=speed, thr=gas, brk=brake,
                steer=steer, steer_raw=steer,
                gear=gear - 1, valid=(in_pit == 0), last_lap_ms=ilast, meta=dict(meta, tyre=tyre), x=cx, y=cz,
                car=_wstr(static, ST_CAR), track=_wstr(static, ST_TRACK))


class SteerNorm:
    """El volante de AC puede llegar en grados o ya normalizado: se escala por el maximo visto."""

    def __init__(self):
        self.m = 1.0

    def __call__(self, v):
        self.m = max(self.m, abs(v))
        return v / self.m if self.m > 1.5 else max(-1.0, min(1.0, v))


# tamanos minimos que necesitamos (menores que las paginas reales, para que abrirlas nunca falle por exceso)
AC_PAGES = (("physics", "acpmf_physics", 40), ("graphics", "acpmf_graphics", 272), ("static", "acpmf_static", 200))


FILE_MAP_READ = 0x0004


def _ac_windows_api():
    import ctypes as C
    from ctypes import wintypes as W
    k = C.WinDLL("kernel32", use_last_error=True)
    k.OpenFileMappingW.argtypes = (W.DWORD, W.BOOL, W.LPCWSTR)
    k.OpenFileMappingW.restype = W.HANDLE
    k.MapViewOfFile.argtypes = (W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.c_size_t)
    k.MapViewOfFile.restype = C.c_void_p
    k.UnmapViewOfFile.argtypes = (C.c_void_p,)
    k.UnmapViewOfFile.restype = W.BOOL
    k.CloseHandle.argtypes = (W.HANDLE,)
    k.CloseHandle.restype = W.BOOL
    return k, C.string_at, lambda: C.WinError(C.get_last_error())


def _read_ac_page(api, tag, size, extended=None):
    k, copy, last_error = api
    handle = k.OpenFileMappingW(FILE_MAP_READ, False, "Local\\" + tag)
    if not handle:
        raise last_error()
    try:
        count = extended or size
        view = k.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, count)
        if not view and extended is not None:
            count = size  # pagina estatica antigua
            view = k.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, count)
        if not view:
            raise last_error()
        try:
            return copy(view, count)
        finally:
            if not k.UnmapViewOfFile(view):
                raise last_error()
    finally:
        if not k.CloseHandle(handle):
            raise last_error()


def read_ac_once(api):
    """Abre paginas existentes, copia y suelta cada vista antes de devolver la muestra."""
    return parse_ac(*(_read_ac_page(api, tag, size, ST_LAYOUT + 66 if k == "static" else None)
                      for k, tag, size in AC_PAGES))


def ac_samples(hz=60, say=print, *, api=None, clock=None):
    if clock is None:
        import time as clock
    if api is None:
        if sys.platform != "win32":
            say("Assetto Corsa solo expone su memoria compartida en Windows (esto es %s)." % sys.platform)
            raise SystemExit(1)
        api = _ac_windows_api()
    norm = SteerNorm(); last_msg = None; t_msg = 0.0
    while True:
        try:
            s = read_ac_once(api)
        except OSError as e:
            if last_msg != "waiting" or clock.monotonic() - t_msg > 30:
                say("Esperando la memoria compartida de Assetto Corsa (%s). Abre el juego y entra en pista." % e)
                last_msg = "waiting"; t_msg = clock.monotonic()
            yield None
            clock.sleep(2)
            continue
        if s is None:
            if last_msg != "off" or clock.monotonic() - t_msg > 30:
                say("Assetto Corsa abierto pero no estas en pista en vivo (menu, pausa o replay). Esperando...")
                last_msg = "off"; t_msg = clock.monotonic()
            yield None
            clock.sleep(0.5)
            continue
        if last_msg != "ok":
            say("Leyendo Assetto Corsa: %s en %s" % (s["car"] or "?", s["track"] or "?"))
            last_msg = "ok"
        s["steer"] = norm(s["steer_raw"])
        yield s
        clock.sleep(1.0 / hz)
