"""Vueltas simuladas realistas y paquetes con el formato real, para probar sin juego."""
import math, random, struct
from . import sources as S

TRACK_LEN = 5300.0
DS = 2.0  # paso en metros

# Puntos de control de un circuito cerrado (km). Recta larga, horquilla, chicane, eses y curva rapida.
_CTRL = [(0.0, 0.0), (1.1, -0.05), (2.0, 0.0), (2.55, 0.25), (2.7, 0.65), (2.35, 0.85), (2.0, 0.65),
         (1.75, 0.95), (1.9, 1.35), (2.3, 1.55), (2.35, 2.0), (1.8, 2.3), (1.2, 2.1), (0.85, 1.75),
         (0.5, 1.9), (0.2, 1.6), (0.3, 1.2), (-0.15, 1.0), (-0.5, 0.55), (-0.35, 0.1)]


def _spline(ctrl, per=60):
    n = len(ctrl); pts = []
    for i in range(n):
        p0, p1, p2, p3 = ctrl[(i - 1) % n], ctrl[i], ctrl[(i + 1) % n], ctrl[(i + 2) % n]
        for k in range(per):
            t = k / per
            pts.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t * t
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t ** 3) for j in (0, 1)))
    return pts


def _build_track():
    pts = _spline(_CTRL)
    # longitud y reescalado a TRACK_LEN metros, remuestreo uniforme cada DS
    seg = [math.dist(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    L = sum(seg); sc = TRACK_LEN / L
    pts = [(x * sc, y * sc) for x, y in pts]
    cum = [0.0]
    for i in range(len(pts)):
        cum.append(cum[-1] + math.dist(pts[i], pts[(i + 1) % len(pts)]))
    n = int(TRACK_LEN // DS)
    xs, ys = [], []
    j = 0
    for i in range(n):
        s = i * cum[-1] / n
        while cum[j + 1] < s:
            j += 1
        f = (s - cum[j]) / (cum[j + 1] - cum[j])
        a, b = pts[j], pts[(j + 1) % len(pts)]
        xs.append(a[0] + (b[0] - a[0]) * f); ys.append(a[1] + (b[1] - a[1]) * f)
    ds = cum[-1] / n
    # curvatura con signo: cambio de rumbo / distancia, suavizada ~30 m
    hd = [math.atan2(ys[(i + 1) % n] - ys[i], xs[(i + 1) % n] - xs[i]) for i in range(n)]
    k = []
    for i in range(n):
        d = hd[(i + 1) % n] - hd[i]
        d = (d + math.pi) % (2 * math.pi) - math.pi
        k.append(d / ds)
    w = 8
    ks = [sum(k[(i + j) % n] for j in range(-w, w + 1)) / (2 * w + 1) for i in range(n)]
    return xs, ys, ks, ds


XS, YS, KS, DSM = _build_track()
NPTS = len(XS)


def _smooth_noise(rnd, n, width):
    raw = [rnd.gauss(0, 1) for _ in range(n)]
    out = []
    for i in range(n):
        out.append(sum(raw[(i + j) % n] for j in range(-width, width + 1)) / math.sqrt(2 * width + 1))
    return out


def _avg(v, w):
    n = len(v)
    return [sum(v[(i + j) % n] for j in range(-w, w + 1)) / (2 * w + 1) for i in range(n)]


def sim_lap(seed=0, grip=1.0, brake=1.0, exit=1.0, noise=1.0, hz=60):
    """Una vuelta. grip<1: menos velocidad en curva. brake<1: frenas antes y mas suave.
    exit<1: aceleras mas tarde y mas timido en la salida. Devuelve (muestras, tiempo de vuelta ms)."""
    rnd = random.Random(seed)
    n = NPTS
    jit = [1 + 0.025 * x for x in _smooth_noise(rnd, n, 45)]       # variacion de ritmo a lo largo de la vuelta
    jb = [1 + 0.07 * x for x in _smooth_noise(rnd, n, 60)]
    A_LAT = 25.0 * grip; A_BRK = 26.0 * brake; VTOP = 88.0
    vlim = [min(VTOP, math.sqrt(A_LAT * jit[i] / max(abs(KS[i]), 1e-5))) for i in range(n)]
    v = vlim[:]
    for _ in range(2):
        for i in range(2 * n - 1, -1, -1):                          # pasada hacia atras (frenada)
            a, b = i % n, (i + 1) % n
            v[a] = min(v[a], math.sqrt(v[b] ** 2 + 2 * A_BRK * jb[a] * DSM), vlim[a])
    ex_pen = _avg([max(0.0, 1.0 - exit)] * n, 1)
    for _ in range(2):
        for i in range(2 * n):                                      # pasada hacia delante (traccion)
            a, b = i % n, (i + 1) % n
            lat = (v[a] ** 2 * abs(KS[a])) / (A_LAT * 1.05)
            avail = 11.0 * max(0.0, 1 - v[a] / 100.0) * math.sqrt(max(0.04, 1 - min(lat, 0.98) ** 2))
            # salida timida: menos aceleracion mientras aun giras
            avail *= 1 - ex_pen[a] * min(1.0, lat * 1.2) * 1.3
            v[b] = min(v[b], vlim[b], math.sqrt(v[a] ** 2 + 2 * max(avail, 0.3) * DSM))
    # tiempo y controles
    t = [0.0]
    for i in range(n):
        j = (i + 1) % n
        t.append(t[-1] + 2 * DSM / (v[i] + v[j]))
    ax = [((v[(i + 1) % n] ** 2 - v[i] ** 2) / (2 * DSM)) for i in range(n)]
    ax = _avg(ax, 2)
    brk, thr = [], []
    for i in range(n):
        lat = min(1.0, v[i] ** 2 * abs(KS[i]) / (A_LAT * 1.05))
        b = 0.0
        if ax[i] < -1.0:
            b = min(1.0, (-ax[i] / (A_BRK * 0.85)) ** 0.8)
        avail = 11.0 * max(0.0, 1 - v[i] / 100.0) * math.sqrt(max(0.04, 1 - lat ** 2))
        if ax[i] > 0.3:
            th = min(1.0, 0.25 + ax[i] / max(avail, 0.5) * 0.9 + 0.1)
        elif v[i] > VTOP - 1.0:
            th = 1.0
        else:
            th = 0.0 if b > 0 else 0.30 + 0.15 * (1 - lat)
        brk.append(b if b > 0 else 0.0); thr.append(0.0 if b > 0.05 else th)
    # presion de freno: pico al inicio y se va soltando hacia el vertice (trail braking)
    i = 0
    while i < n:
        if brk[i] > 0:
            j = i
            while j < n and brk[j] > 0:
                j += 1
            m = max(j - i, 1)
            peak = 1.12 + 0.2 * rnd.random()
            for q in range(i, j):
                p = (q - i) / m
                up = min(1.0, (q - i) / 5.0)
                brk[q] = brk[q] * 0 + peak * up * (0.22 + 0.78 * (1 - p) ** 0.9)
            i = j
        else:
            i += 1
    brk = _avg(brk, 2)
    steer = _avg([max(-1.0, min(1.0, KS[i] * 48.0)) for i in range(n)], 4)
    T = t[-1]
    samples = []
    idx = 0; tt = 0.0; dt = 1.0 / hz
    th_cur = 0.0; bk_cur = 0.0; st_cur = 0.0
    rate_up = 2.4 * max(exit, 0.2)
    while tt < T:
        while idx < n - 1 and t[idx + 1] <= tt:
            idx += 1
        fr = (tt - t[idx]) / max(t[idx + 1] - t[idx], 1e-6)
        j = (idx + 1) % n
        lin = lambda arr: arr[idx] + (arr[j] - arr[idx]) * fr
        sp = lin(v) * 3.6 + rnd.gauss(0, 0.15) * noise
        th_t, bk_t, st_t = lin(thr), lin(brk), lin(steer)
        th_cur = min(th_t, th_cur + rate_up * dt) if th_t > th_cur else max(th_t, th_cur - 9.0 * dt)
        bk_cur = min(bk_t, bk_cur + 14.0 * dt) if bk_t > bk_cur else max(bk_t, bk_cur - 6.0 * dt)
        st_cur += (st_t - st_cur) * min(1.0, 9.0 * dt)
        gear = max(1, min(8, int((sp - 55) / 33) + 2)) if sp > 45 else 1
        samples.append(((idx + fr) / n, tt * 1000.0, sp,
                        max(0.0, min(1.0, th_cur + rnd.gauss(0, 0.004) * noise)),
                        max(0.0, min(1.0, bk_cur + rnd.gauss(0, 0.004) * noise)),
                        max(-1.0, min(1.0, st_cur + rnd.gauss(0, 0.006) * noise)), gear,
                        lin(XS), lin(YS)))
        tt += dt
    return samples, int(round(T * 1000))


# ---------------- paquetes UDP de F1 26 ----------------
def f1_header(pid, t, frame, player=0):
    return S.HDR.pack(2026, 26, 1, 0, 1, pid, 0x1122334455667788, t, frame, frame, player, 255)


def f1_session(track_len=int(TRACK_LEN), track_id=11):
    body = S.SES_TRACKLEN.pack(0, 30, 22, 5, track_len, 10, track_id)
    return f1_header(1, 0.0, 0) + body + b"\x00" * (926 - 29 - len(body))


def f1_lap(sample, lap_num, last_ms, invalid=0, frame=0):
    dist = sample[0] * TRACK_LEN
    one = bytearray(S.LAP_SZ)
    S.LAP.pack_into(one, 0, last_ms, int(sample[1]), 0, 0, 0, 0, 0, 0, 0, 0, dist, dist, 0.0, 1, lap_num, 0, 0, 0, invalid, 0)
    return f1_header(2, sample[1] / 1000.0, frame) + bytes(one) + b"\x00" * (S.LAP_SZ * 23 + 2)


def f1_tel(sample, frame=0):
    one = bytearray(S.TEL_SZ)
    S.TEL.pack_into(one, 0, int(sample[2]), sample[3], sample[5], sample[4], 0, sample[6], 9000, 0, 0, 0)
    return f1_header(6, sample[1] / 1000.0, frame) + bytes(one) + b"\x00" * (S.TEL_SZ * 23 + 3)


def f1_motion(sample, frame=0):
    one = bytearray(S.MOT_SZ)
    struct.pack_into("<fff", one, 0, sample[7], 0.0, sample[8])
    return f1_header(0, sample[1] / 1000.0, frame) + bytes(one) + b"\x00" * (S.MOT_SZ * 23)


# ---------------- paginas de memoria de AC ----------------
def ac_buffers(sample, completed, last_ms, car="ks_ferrari_488_gt3", track="monza", status=2, steer_scale=1.0, track_layout=""):
    phys = bytearray(800); gr = bytearray(1024); st = bytearray(800)
    struct.pack_into("<ifffiifff", phys, 0, 1, sample[3], sample[4], 30.0, sample[6] + 1, 8000, sample[5] * steer_scale, sample[2], 0.0)
    struct.pack_into("<i", gr, 4, status)
    gr[176:176 + 66] = "Soft".encode("utf-16-le").ljust(66, b"\x00")
    struct.pack_into("<i", gr, 132, completed)
    struct.pack_into("<i", gr, 140, int(sample[1]))
    struct.pack_into("<i", gr, 144, last_ms)
    struct.pack_into("<f", gr, 248, sample[0])
    struct.pack_into("<fff", gr, 252, sample[7], 0.0, sample[8])
    st[68:68 + 66] = car.encode("utf-16-le").ljust(66, b"\x00")
    st[134:134 + 66] = track.encode("utf-16-le").ljust(66, b"\x00")
    st[524:590] = track_layout.encode("utf-16-le").ljust(66, b"\x00")
    return bytes(phys), bytes(gr), bytes(st)
