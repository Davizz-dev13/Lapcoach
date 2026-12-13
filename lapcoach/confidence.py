"""Filtro de falsas alarmas: un consejo solo sale si la diferencia supera tu propia variacion normal.

Para cada curva se mide cuanto varias TU entre vueltas limpias (mediana y MAD, robusto a una
vuelta rara) y se compara con la diferencia contra la referencia. Ademas se exige que supere el
ruido de medida, que se repita, que explique el tiempo perdido y que el contexto sea comparable.
"""
import statistics
from . import core

N = core.N
K_MAD = 1.4826            # MAD -> desviacion tipica equivalente (distribucion normal)
Z_MIN = 2.5               # una desviacion menor que 2.5 sigma propias es variacion normal
QUICK = 1.07              # vueltas por encima del 107% de la mejor no cuentan como ritmo
MIN_CLEAN = 3
FLOOR_BINS = 1.5          # ruido de posicion: 1.5 casillas (~6.6 m en 5 km)
FLOOR_KMH = 2.0
FLOOR_MS = 15.0
LEVELS = ("baja", "media", "alta")

CAUSES = {
    "brk_early": "frenas {v} m antes que la referencia",
    "brk_late": "frenas {v} m mas tarde que la referencia y llegas pasado a la curva",
    "vmin": "velocidad minima {v} km/h menor que la referencia",
    "thr_late": "aceleras a fondo {v} m mas tarde en la salida",
    "brk_soft": "frenada mas suave (pico {v} puntos menos que la referencia)",
    "trail": "sigues con freno despues del vertice ({v} m mas que la referencia)",
    "steer": "muchas mas correcciones de volante ({v} mas que la referencia)",
    "gear_long": "vas una marcha mas larga que la referencia en el vertice ({v})",
    "gear_short": "vas una marcha mas corta que la referencia en el vertice ({v})",
}


def robust(xs):
    """(mediana, sigma robusta). Con menos de 3 datos no hay sigma: None."""
    if len(xs) < MIN_CLEAN:
        return (statistics.median(xs) if xs else 0.0), None
    m = statistics.median(xs)
    return m, K_MAD * statistics.median([abs(x - m) for x in xs])


def same_context(a, b):
    """Mismo neumatico y mismo tiempo, si ambas vueltas lo traen. Si falta el dato, se acepta."""
    for k in ("tyre", "weather"):
        if k in a.meta and k in b.meta and a.meta[k] != b.meta[k]:
            return False
    return True


def clean_laps(laps, like):
    """Vueltas comparables: validas, completas, mismo coche/circuito/contexto y con ritmo real."""
    c = [l for l in laps if core.reference_ok(l)
         and core.lap_key(l) == core.lap_key(like) and same_context(l, like)]
    if not c:
        return []
    best = min(l.lap_time_ms for l in c)
    return [l for l in c if l.lap_time_ms <= best * QUICK]


def corner_table(lap, corners):
    r = core.resample(lap)
    return [core._metrics(r, c) for c in corners], r


# La referencia es la mejor de N vueltas: ya es un extremo favorable. Valor esperado del maximo de N
# normales estandar; se suma al umbral para no confundir "tu mejor dia" con un fallo tuyo.
EXTREME = {0: 0.0, 1: 0.0, 2: 0.56, 3: 0.85, 4: 1.03, 5: 1.16, 6: 1.27, 7: 1.35, 8: 1.42, 9: 1.49, 10: 1.54}


def _dev(ma, mb, L):
    m = L / (N - 1)
    return {"brk": (ma["brk_on"] - mb["brk_on"]) * m, "thr": (ma["thr_on"] - mb["thr_on"]) * m,
            "vmin": ma["min_speed"] - mb["min_speed"], "peak": ma["peak_brake"] - mb["peak_brake"],
            "trail": (ma["trail"] - mb["trail"]) * m, "corr": ma["corr"] - mb["corr"],
            "gear": ma["gear_apex"] - mb["gear_apex"], "_gear_a": ma["gear_apex"], "_gear_b": mb["gear_apex"],
            "t": ma["t"] - mb["t"], "te": ma["t_entry"] - mb["t_entry"], "tx": ma["t_exit"] - mb["t_exit"], "ve": ma["v_end"] - mb["v_end"], "rel": ma["rel"] - mb["rel"], "thr_rate": ma["thr_rate"] - mb["thr_rate"], "corx": ma["corx"] - mb["corx"], "corn": ma["corn"] - mb["corn"], "steer_x": ma["steer_x"] - mb["steer_x"], "_rel_a": ma["rel"], "_rel_b": mb["rel"], "_tr_a": ma["thr_rate"], "_tr_b": mb["thr_rate"]}


def _sig(vals, floor):
    """Tu variacion normal medida (0 si no hay datos suficientes) y si se pudo medir."""
    m, s = robust(vals)
    return (s or 0.0), s is not None


def _flags(dv, sg, c, r_a, zmin=Z_MIN, fl=None):
    """Causas que superan a la vez tu variacion normal (zmin veces sigma) y el suelo de medida."""
    fl = fl or FLOORS
    th = lambda k: max(fl[k], zmin * sg[k])
    z = lambda x, k: abs(x) / max(sg[k], fl[k] / Z_MIN)
    out = {}
    if dv["brk"] <= -th("brk"): out["brk_early"] = (-dv["brk"], z(dv["brk"], "brk"))
    if dv["brk"] >= th("brk") and dv["vmin"] <= -th("vmin"): out["brk_late"] = (dv["brk"], z(dv["brk"], "brk"))
    if dv["vmin"] <= -th("vmin"): out["vmin"] = (-dv["vmin"], z(dv["vmin"], "vmin"))
    if dv["thr"] >= th("thr"): out["thr_late"] = (dv["thr"], z(dv["thr"], "thr"))
    if dv["peak"] <= -max(0.2, th("peak")): out["brk_soft"] = (-dv["peak"] * 100, z(dv["peak"], "peak"))
    if dv["trail"] >= th("trail"): out["trail"] = (dv["trail"], z(dv["trail"], "trail"))
    if dv["corr"] >= max(6, th("corr")): out["steer"] = (dv["corr"], z(dv["corr"], "corr"))
    if dv["gear"] >= th("gear"): out["gear_long"] = ("%da vs %da" % (dv["_gear_a"], dv["_gear_b"]), z(dv["gear"], "gear"))
    if dv["gear"] <= -th("gear"): out["gear_short"] = ("%da vs %da" % (dv["_gear_a"], dv["_gear_b"]), z(-dv["gear"], "gear"))
    return out


FLOORS = {"brk": 1.5 * 5000.0 / (N - 1), "thr": 1.5 * 5000.0 / (N - 1), "vmin": FLOOR_KMH, "peak": 0.05,
          "trail": 3.0 * 5000.0 / (N - 1), "corr": 2, "gear": 1.0, "t": FLOOR_MS, "te": FLOOR_MS, "tx": FLOOR_MS, "ve": FLOOR_KMH, "rel": 0.0, "thr_rate": 0.0, "corx": 2, "corn": 2, "steer_x": 0.03}


def _explained_ms(key, dv, ma, L):
    """Tiempo que la causa podria explicar fisicamente (aproximacion cinematica, t = d / v)."""
    span = max(1, (ma["_e"] - ma["_s"])) * L / (N - 1)
    v = max(ma["min_speed"], 20.0) / 3.6
    if key == "vmin":
        return span * (-dv["vmin"] / 3.6) / (v * v) * 1000
    if key == "thr_late":
        return 0.5 * dv["thr"] / max(v, 10.0) * 1000 * 0.5
    if key == "brk_late":
        return 0.5 * abs(dv["vmin"] / 3.6) / 8.0 * 1000
    return None   # frenar antes, frenada suave, arrastre, volante: causa sin formula cerrada, solo cuenta como indicio


DIAG_NAMES = {"under": "Subviraje por entrar pasado", "early": "Entrada demasiado prudente", "slow": "Curva lenta de entrada a salida",
              "exit": "Perdida en la salida", "entry": "Perdida en la entrada"}


def diagnose(dv, sg, fl, zm, strict=True):
    """Diagnostico causal por curva a partir de CUANDO se pierde (entrada, salida) y de QUE hace la telemetria
    (frenada, velocidad en el vertice, gas, volante). Devuelve un dict o None.
    strict: umbrales = max(suelo del sensor, zm x tu variacion normal). No estricto: solo el suelo (criterio anterior)."""
    th = (lambda k: max(fl[k], zm * sg[k])) if strict else (lambda k: fl[k])
    de, dx = dv["te"], dv["tx"]
    tE, tX = th("te"), th("tx")
    brk_late = dv["brk"] >= th("brk"); brk_early = dv["brk"] <= -th("brk")
    hard = dv["peak"] >= max(0.10, th("peak")); soft = dv["peak"] <= -max(0.10, th("peak"))
    slow = dv["vmin"] <= -th("vmin"); thr_late = dv["thr"] >= th("thr")
    corr = dv["corr"] >= max(4, th("corr"))
    ev = []
    def fmt(flag, text):
        if flag: ev.append(text)
    if de <= -tE and dx >= tX:
        fmt(brk_late, "frenas %d m mas tarde" % round(dv["brk"])); fmt(hard, "frenada mas fuerte (pico +%d puntos)" % round(dv["peak"] * 100))
        fmt(slow, "velocidad minima %d km/h menor" % round(-dv["vmin"])); fmt(thr_late, "gas a fondo %d m mas tarde" % round(dv["thr"]))
        brake_ev = brk_late or hard
        score = 2 + (2 if brake_ev else 0) + (1 if slow else 0) + (1 if thr_late else 0)
        head = "Ganas %d ms en la entrada y pierdes %d ms en la salida" % (round(-de), round(dx))
        if brake_ev:
            txt = head + ", con frenada tardia y/o muy fuerte (" + ", ".join(ev) + "): entras pasado, el coche subvira, el morro se abre y sales lento."
            verdict = "causa probable"
        else:
            txt = head + ", pero la frenada no es mas tardia ni mas fuerte que la referencia: el patron encaja con subviraje, pero la telemetria no basta para afirmar la causa."
            verdict = "senal insuficiente"
        return {"code": "under", "text": txt, "score": score, "evidence": ev, "verdict": verdict, "brake_ev": brake_ev, "phase": [round(de), round(dx)]}
    if de >= tE and dx <= -tX:
        fmt(brk_early, "frenas %d m antes" % round(-dv["brk"])); fmt(soft, "frenada mas suave (pico %d puntos menos)" % round(-dv["peak"] * 100))
        net = de + dx
        score = 2 + (2 if (brk_early or soft) else 0)
        txt = "Pierdes %d ms en la entrada y ganas %d ms en la salida" % (round(de), round(-dx))
        txt += (": " + ", ".join(ev) + ". Frenas con margen y lo recuperas saliendo; ") if ev else ": la telemetria no muestra por que; "
        txt += "neto %+d ms" % round(net) + (" (compensa, no es un fallo)." if net <= max(FLOOR_MS, tE) else ".")
        return {"code": "early", "text": txt, "score": score if net > max(FLOOR_MS, tE) else min(score, 3), "evidence": ev,
                "verdict": "causa probable" if ev else "senal insuficiente", "brake_ev": bool(ev), "phase": [round(de), round(dx)]}
    if de >= tE and dx >= tX:
        fmt(slow, "velocidad minima %d km/h menor" % round(-dv["vmin"])); fmt(thr_late, "gas a fondo %d m mas tarde" % round(dv["thr"]))
        fmt(brk_early, "frenas %d m antes" % round(-dv["brk"]))
        score = 2 + (2 if slow else 0) + (1 if thr_late else 0)
        txt = "Pierdes %d ms en la entrada y %d ms en la salida" % (round(de), round(dx))
        txt += (": " + ", ".join(ev) + ": pasas lento por toda la curva (poca velocidad en el vertice), no es un solo error de frenada.") if slow else \
               ": ninguna metrica medida lo explica con seguridad, la senal no basta para afirmar la causa."
        return {"code": "slow", "text": txt, "score": score, "evidence": ev, "verdict": "causa probable" if slow else "senal insuficiente",
                "brake_ev": False, "phase": [round(de), round(dx)]}
    if dx >= tX and abs(de) < tE:
        fmt(thr_late, "gas a fondo %d m mas tarde" % round(dv["thr"])); fmt(corr, "%d correcciones de volante mas" % round(dv["corr"]))
        score = 2 + (2 if thr_late else 0) + (1 if corr else 0)
        txt = "Pierdes %d ms en la salida y la entrada esta igual" % round(dx)
        txt += (": " + ", ".join(ev) + (": traccion o gas tardio al salir; las correcciones de volante apuntan a sobreviraje solo si se repiten." if corr else ": aceleras tarde al salir.")) if ev else \
               ": la telemetria no muestra una causa clara, la senal no basta para afirmar la causa."
        return {"code": "exit", "text": txt, "score": score, "evidence": ev, "verdict": "causa probable" if ev else "senal insuficiente",
                "brake_ev": False, "phase": [round(de), round(dx)]}
    if de >= tE and abs(dx) < tX:
        fmt(brk_early, "frenas %d m antes" % round(-dv["brk"])); fmt(soft, "frenada mas suave (pico %d puntos menos)" % round(-dv["peak"] * 100)); fmt(slow, "velocidad minima %d km/h menor" % round(-dv["vmin"]))
        score = 2 + (2 if ev else 0)
        txt = "Pierdes %d ms en la entrada y la salida esta igual" % round(de)
        txt += (": " + ", ".join(ev) + ".") if ev else ": la telemetria no muestra por que, la senal no basta para afirmar la causa."
        return {"code": "entry", "text": txt, "score": score, "evidence": ev, "verdict": "causa probable" if ev else "senal insuficiente",
                "brake_ev": bool(ev), "phase": [round(de), round(dx)]}
    return None


def diag_level(score, rep, known, verdict, ref_external):
    pts = score + (1 if rep >= 2 else 0)
    lvl = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
    if verdict == "senal insuficiente": lvl = "baja"
    if not known and lvl == "alta": lvl = "media"
    if not ref_external and lvl == "alta": lvl = "media"
    return lvl, pts


LONG_STRAIGHT_M = 450.0  # a partir de esta distancia hasta la siguiente curva se valora el compromiso entrada/salida
CHAIN_GAP_M = 350.0   # curvas a menos de esta distancia entre el final de una y el inicio de la siguiente se consideran encadenadas


def chains(res, corners, tabs_lap, tabs_ref, pool_tabs, L, zm, n_clean, known_all, ref_external, rl=None, rr=None, spans=(), pool_spans=None):
    from .routes import intersects
    """Dependencias entre curvas consecutivas, con datos medidos: velocidad al final de la primera,
    distancia hasta la siguiente y tiempo perdido o ganado en cada una."""
    m = L / (N - 1); out = []
    for i in range(len(corners) - 1):
        j = i + 1
        gap = (corners[j].get("pre", corners[j]["start"]) - corners[i]["end"]) * m
        if gap > max(CHAIN_GAP_M, 10000.0):
            continue
        ra, rb = res[i], res[j]
        if intersects(spans, corners[i]["pre"]/(N-1), corners[j]["end"]/(N-1)):
            continue
        long_str = gap >= LONG_STRAIGHT_M
        dve = tabs_lap[i]["v_end"] - tabs_ref[i]["v_end"]
        endpts = corners[i]["pre"]/(N-1), corners[j]["end"]/(N-1)
        sample = [tb[i]["v_end"] for k,tb in enumerate(pool_tabs)
                  if pool_spans is None or not intersects(pool_spans[k], *endpts)]
        sg = robust(sample)[1] if len(sample) >= MIN_CLEAN else None
        thv = max(FLOOR_KMH, zm * (sg or 0.0))
        npair = (ra["noise_ms"] ** 2 + rb["noise_ms"] ** 2) ** 0.5
        la, lb = ra["lost_ms"], rb["lost_ms"]
        v_a = max(tabs_lap[i]["v_end"], 20.0) / 3.6; v_r = max(tabs_ref[i]["v_end"], 20.0) / 3.6
        carried = max(gap, 100.0) * (1 / v_a - 1 / v_r) * 1000 if dve < 0 else 0.0   # ms que cuesta llegar mas lento a lo largo de la recta
        base = (2 if n_clean >= 5 else 1 if n_clean >= MIN_CLEAN else 0) + (1 if gap <= 150 else 0) + (2 if (sg is not None and abs(dve) >= thv) else 0)
        item = None
        if gap <= CHAIN_GAP_M and la <= ra["noise_ms"] and lb > rb["noise_ms"] and dve <= -thv:
            expl = carried
            pts = base + (1 if expl >= 0.3 * lb else 0) + (1 if expl >= 0.6 * lb else 0)
            lvl = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
            if not ref_external and lvl == "alta": lvl = "media"
            if not known_all and lvl == "alta": lvl = "media"
            item = {"kind": "arrastre", "from": ra["corner"], "to": rb["corner"], "gap_m": round(gap), "net_ms": round(la + lb), "level": lvl, "score": pts,
                    "text": "La perdida de T%d (%d ms) viene en parte de T%d: la sales %d km/h mas lento que la referencia y hay %d m hasta la siguiente (se cuentan al menos 100 m de arrastre). Eso explica unos %d ms. T%d en si va bien (%+d ms)." % (
                        rb["corner"], round(lb), ra["corner"], round(-dve), round(gap), round(expl), ra["corner"], round(la)),
                    "why": ["velocidad de salida de T%d: %d km/h menos (tu variacion normal: %s)" % (ra["corner"], round(-dve), ("%.1f km/h" % sg) if sg is not None else "sin medir"),
                            "distancia entre curvas: %d m" % round(gap), "la trazada de salida no se mide, solo la velocidad"]}
        elif gap <= CHAIN_GAP_M and ((la > ra["noise_ms"] and lb < -rb["noise_ms"]) or (lb > rb["noise_ms"] and la < -ra["noise_ms"])):
            first_lose = la > ra["noise_ms"]
            net = la + lb
            if abs(net) <= npair or net < 0:
                kind, txt, lvl = "sacrificio_compensa", "T%d %s %d ms y T%d %s %d ms: el neto de las dos juntas es %+d ms, compensa. No es un fallo." % (
                    ra["corner"], "pierde" if la > 0 else "gana", abs(round(la)), rb["corner"], "pierde" if lb > 0 else "gana", abs(round(lb)), round(net)), None
            else:
                kind, txt, lvl = "sacrificio_no_compensa", "T%d %s %d ms y T%d %s %d ms: el neto de las dos juntas es %+d ms, no compensa (supera el ruido de las dos, %d ms)." % (
                    ra["corner"], "pierde" if la > 0 else "gana", abs(round(la)), rb["corner"], "pierde" if lb > 0 else "gana", abs(round(lb)), round(net), round(npair)), None
            pts = base + (1 if (first_lose and dve > 0) else 0)
            lvl = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
            if not ref_external and lvl == "alta": lvl = "media"
            item = {"kind": kind, "from": ra["corner"], "to": rb["corner"], "gap_m": round(gap), "net_ms": round(net), "level": lvl, "score": pts, "text": txt,
                    "why": ["neto del par %+d ms frente a un ruido combinado de %d ms" % (round(net), round(npair)), "distancia entre curvas: %d m" % round(gap),
                            "velocidad de salida de T%d: %+d km/h" % (ra["corner"], round(dve))]}
        # recta larga despues de la curva: sacrificar la entrada para salir mejor
        straight = (corners[j].get("pre", corners[j]["start"]) - corners[i]["end"]) * m
        if item is None and straight >= LONG_STRAIGHT_M and rl is not None:
            ent = tabs_lap[i]["t_entry"] - tabs_ref[i]["t_entry"]
            pre_i = corners[i].get("pre", corners[i]["start"]); pj = corners[j].get("pre", corners[j]["start"])
            after = (rl["t_ms"][pj] - rl["t_ms"][corners[i]["apex"]]) - (rr["t_ms"][pj] - rr["t_ms"][corners[i]["apex"]])
            if ent > max(FLOOR_MS, ra["noise_ms"] * 0.5):
                net = ent + after
                ok = net <= max(FLOOR_MS, ra["noise_ms"])
                pts = base + (1 if dve > 0 else 0)
                lvl = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
                if not ref_external and lvl == "alta": lvl = "media"
                item = {"kind": "recta_compensa" if ok else "recta_no_compensa", "from": ra["corner"], "to": rb["corner"], "gap_m": round(straight),
                        "net_ms": round(net), "level": lvl, "score": pts,
                        "text": ("T%d precede una recta de %d m: pierdes %d ms en la entrada y ganas %d ms desde el vertice hasta el final de la recta; neto %+d ms, " % (
                            ra["corner"], round(straight), round(ent), round(-after), round(net))) + ("compensa. Una entrada mas lenta aqui no es un error." if ok else "no compensa: la entrada lenta no se paga en la recta."),
                        "why": ["recta posterior de %d m (minimo para valorarla: %d m)" % (round(straight), round(LONG_STRAIGHT_M)),
                                "velocidad al final de T%d: %+d km/h frente a la referencia" % (ra["corner"], round(dve)), "neto = entrada + vertice a final de recta, medido"]}
        if item:
            item["classic_level"] = "media" if item["level"] == "baja" else item["level"]
            out.append(item)
    return out


REL_FLOOR = 0.06      # caida minima de freno por muestra (fraccion) para hablar de suelta brusca
RATE_FLOOR = 0.05     # subida minima de acelerador por muestra


def extras(dv, sg, zm, lost, noise, n_clean, rep_ok, ref_external, known):
    """Reglas extra con datos medidos: suelta brusca del freno y derrape en la salida por exceso de gas."""
    out = []
    def lvl_of(pts):
        l = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
        if not ref_external and l == "alta": l = "media"
        if not known and l == "alta": l = "media"
        return l
    base = (2 if n_clean >= 5 else 1 if n_clean >= MIN_CLEAN else 0)
    # 1) suelta brusca del freno
    th = max(REL_FLOOR, zm * sg["rel"])
    if dv["rel"] >= th and dv["_rel_b"] > 0 and dv["_rel_a"] >= 1.5 * dv["_rel_b"]:
        ev = ["la caida del freno es %.1f veces mas rapida que en la referencia (%.2f vs %.2f por muestra)" % (dv["_rel_a"] / dv["_rel_b"], dv["_rel_a"], dv["_rel_b"])]
        pts = base + (1 if dv["rel"] >= 2 * th else 0)
        effect = 0
        if dv["corr"] >= 2: effect += 1; ev.append("%d correcciones de volante mas en la curva" % dv["corr"])
        if dv["vmin"] <= -FLOOR_KMH: effect += 1; ev.append("velocidad minima %d km/h menor" % round(-dv["vmin"]))
        if lost > noise: effect += 1; ev.append("la curva pierde %d ms, sobre su ruido (%d ms)" % (round(lost), round(noise)))
        if effect >= 2 and lost > noise:
            out.append({"code": "release", "title": "Sueltas el freno demasiado de golpe", "level": lvl_of(pts + effect), "score": pts + effect, "evidence": ev,
                        "text": "Sueltas el freno mas bruscamente que la referencia y la curva pierde tiempo con efecto medido (volante o velocidad): el coche pierde apoyo delantero. Prueba a soltarlo de forma progresiva."})
        else:
            out.append({"code": "release", "title": "Suelta de freno brusca, sin efecto probado", "level": "baja", "score": pts, "evidence": ev,
                        "text": "La suelta es mas brusca que la referencia, pero no hay efecto medido que lo ligue a tiempo perdido: no se afirma que sea un fallo."})
    # 2) derrape en la salida por exceso de gas
    thr = max(RATE_FLOOR, zm * sg["thr_rate"])
    early = dv["thr"] <= -max(FLOOR_MS * 0, 1e-9)
    if dv["thr_rate"] >= thr and dv["_tr_a"] >= 1.5 * max(dv["_tr_b"], 1e-6):
        ev = ["el acelerador sube %.1f veces mas rapido que en la referencia (%.2f vs %.2f por muestra)" % (dv["_tr_a"] / max(dv["_tr_b"], 1e-6), dv["_tr_a"], dv["_tr_b"])]
        pts = base + (1 if dv["thr_rate"] >= 2 * thr else 0)
        effect = 0
        if dv["corx"] >= max(2, zm * sg["corx"]): effect += 2; ev.append("%d correcciones de volante mas en la salida" % dv["corx"])
        if dv["ve"] <= -max(FLOOR_KMH, zm * sg["ve"]): effect += 1; ev.append("sales %d km/h mas lento" % round(-dv["ve"]))
        if dv["tx"] > max(FLOOR_MS, zm * sg["tx"]): effect += 1; ev.append("la fase de salida pierde %d ms" % round(dv["tx"]))
        if effect >= 2 and dv["tx"] > 0:
            out.append({"code": "oversteer", "title": "Derrape en la salida por exceso de gas", "level": lvl_of(pts + effect), "score": pts + effect, "evidence": ev,
                        "text": "Das gas mas rapido que la referencia y la salida lo paga (volante corregido o velocidad perdida). Dosifica el acelerador al abrir el volante."})
        else:
            out.append({"code": "oversteer", "title": "Gas agresivo, sin derrape probado", "level": "baja", "score": pts, "evidence": ev,
                        "text": "El gas sube mas rapido que la referencia, pero sin correcciones de volante ni perdida de velocidad de salida que lo confirmen: senal insuficiente."})

    # 3) sobreviraje en la entrada inducido por el freno (transferencia de carga hacia delante)
    brake_ev = []
    if dv["peak"] >= 0.10: brake_ev.append("frenas mas fuerte (pico +%d%%)" % round(dv["peak"] * 100))
    if dv["trail"] >= max(FLOOR_MS * 0, 20.0): brake_ev.append("arrastras el freno %d m mas dentro de la curva" % round(dv["trail"]))
    if dv["_rel_b"] > 0 and dv["rel"] >= max(REL_FLOOR, zm * sg["rel"]): brake_ev.append("sueltas el freno mas rapido")
    if brake_ev and dv["corn"] >= max(2, zm * sg["corn"]):
        ev = brake_ev + ["%d correcciones de volante mas durante la entrada" % dv["corn"]]
        pts = base; eff = 0
        if dv["te"] > max(FLOOR_MS, zm * sg["te"]): eff += 1; ev.append("la entrada pierde %d ms" % round(dv["te"]))
        if dv["vmin"] <= -FLOOR_KMH: eff += 1; ev.append("velocidad minima %d km/h menor" % round(-dv["vmin"]))
        if eff >= 1 and lost > noise:
            out.append({"code": "os_induced", "title": "Posible sobreviraje de entrada inducido por el freno", "level": "media" if lvl_of(pts + eff + 1) != "baja" else "baja", "score": pts + eff + 1, "evidence": ev,
                        "text": "Frenas fuerte o arrastras el freno y el volante se corrige mas en la entrada, con tiempo perdido. Es compatible con sobreviraje por transferencia de carga. Con volante, velocidad, freno y gas no se ve el angulo de deriva del coche: no se puede separar de un sobreviraje que no dependa del freno (ajuste del coche, curva con apoyo). Es una hipotesis, no un hecho."})
        else:
            out.append({"code": "os_induced", "title": "Entrada con correcciones, causa no distinguible", "level": "baja", "score": pts, "evidence": ev,
                        "text": "Hay correcciones de volante y freno distinto, pero sin perdida de tiempo medida sobre el ruido: senal insuficiente para hablar de sobreviraje."})
    # 4) subviraje en la salida inducido por el acelerador
    gas_ev = []
    if dv["thr_rate"] >= max(RATE_FLOOR, zm * sg["thr_rate"]): gas_ev.append("el gas sube mas rapido")
    if dv["thr"] <= -20.0: gas_ev.append("das gas a fondo %d m antes" % round(-dv["thr"]))
    if gas_ev and dv["steer_x"] >= max(0.03, zm * sg["steer_x"]) and dv["corx"] < max(2, zm * sg["corx"]):
        ev = gas_ev + ["llevas mas volante en la salida (+%.2f de media) sin correcciones extra: el coche no gira lo que pides" % dv["steer_x"]]
        eff = 0
        if dv["ve"] <= -FLOOR_KMH: eff += 1; ev.append("sales %d km/h mas lento" % round(-dv["ve"]))
        if dv["tx"] > max(FLOOR_MS, zm * sg["tx"]): eff += 1; ev.append("la fase de salida pierde %d ms" % round(dv["tx"]))
        if eff >= 1:
            out.append({"code": "us_induced", "title": "Posible subviraje de salida inducido por el gas", "level": "media" if lvl_of(base + eff + 1) != "baja" else "baja", "score": base + eff + 1, "evidence": ev,
                        "text": "Das gas pronto o fuerte, abres mas volante y sales mas lento: compatible con subviraje por exceso de gas. Con esta telemetria no se distingue de un subviraje de salida que no dependa del gas (ajuste, trazada demasiado cerrada). Es una hipotesis, no un hecho."})
    return out


def assess(lap, ref, laps, L=None, top=99, ref_external=False, comparison=None):
    """Analisis con filtro de falsas alarmas.
    Devuelve (alertas_por_curva, resumen). Cada curva: lost_ms, ruido_ms, alertas [..], estado."""
    L = L or lap.track_len_m or ref.track_len_m or 5000.0
    rb = core.resample(ref)
    from .routes import Comparison, intersects
    comparison = comparison or Comparison([l for l in laps if core.reference_ok(l)])
    corners = comparison.corners(ref)
    mismatch = comparison.spans(lap) + comparison.spans(ref)
    pool = [l for l in clean_laps(laps, lap) if l is not lap]
    tr_ref = [core._metrics(rb, c) for c in corners]
    pool_tabs = [corner_table(l, corners)[0] for l in pool]
    tab_lap, rl_ = corner_table(lap, corners)
    n_clean = len(pool)
    pool_spans = [comparison.spans(l) for l in pool]
    ctx_ok = same_context(lap, ref)
    m = L / (N - 1)
    fl = {"brk": FLOOR_BINS * m, "thr": FLOOR_BINS * m, "vmin": FLOOR_KMH, "peak": 0.05, "trail": FLOOR_BINS * m * 2, "corr": 2, "gear": 1.0, "t": FLOOR_MS, "te": FLOOR_MS, "tx": FLOOR_MS, "ve": FLOOR_KMH, "rel": 0.0, "thr_rate": 0.0, "corx": 2, "corn": 2, "steer_x": 0.03}
    res = []
    for i, c in enumerate(corners):
        for t in (tab_lap[i], tr_ref[i]):
            t["_s"], t["_e"] = c["start"], c["end"]
        a,b = c["pre"]/(N-1), c["end"]/(N-1)
        if intersects(mismatch, a, b):
            res.append({"corner": c["n"], "lost_ms": round(tab_lap[i]["t"]-tr_ref[i]["t"], 1),
                        "noise_ms": 0, "alerts": [], "diag": None, "extras": [],
                        "status": "trazada_no_comparable", "sigma": {"t": 0}})
            continue
        curve_pool = [t for t,s in zip(pool_tabs,pool_spans) if not intersects(s, a, b)]
        nc = len(curve_pool)
        zm = Z_MIN + EXTREME.get(nc, 1.6)
        recent = curve_pool[-4:]
        series = lambda f: [f(tab[i]) for tab in curve_pool]
        sg = {}; known = True
        for k, f in (("brk", lambda x: x["brk_on"] * m), ("thr", lambda x: x["thr_on"] * m), ("vmin", lambda x: x["min_speed"]),
                     ("peak", lambda x: x["peak_brake"]), ("trail", lambda x: x["trail"] * m), ("corr", lambda x: x["corr"]), ("t", lambda x: x["t"]), ("te", lambda x: x["t_entry"]), ("tx", lambda x: x["t_exit"]), ("ve", lambda x: x["v_end"]), ("rel", lambda x: x["rel"]), ("thr_rate", lambda x: x["thr_rate"]), ("corx", lambda x: x["corx"]), ("corn", lambda x: x["corn"]), ("steer_x", lambda x: x["steer_x"]),
                     ("gear", lambda x: x["gear_apex"])):
            sg[k], kn = _sig(series(f), fl[k]); known = known and kn
        dv = _dev(tab_lap[i], tr_ref[i], L)
        lost = dv["t"]
        noise_ms = max(FLOOR_MS, zm * sg["t"])
        flags = _flags(dv, sg, c, tab_lap[i], zm, fl) if lost > 0 else {}
        # una causa solo vale si el tiempo perdido supera el ruido de la curva
        if lost <= noise_ms:
            flags = {}
        # frenar antes no es error si llevas mas velocidad en el vertice y no pierdes tiempo
        if "brk_early" in flags and dv["vmin"] >= 1.0 and lost <= 2 * noise_ms:
            flags.pop("brk_early")
        alerts = []
        habit = {}
        if len(curve_pool) >= MIN_CLEAN and flags:
            med = {k: statistics.median([tb[i][k] for tb in curve_pool]) for k in ("brk_on", "thr_on", "min_speed", "peak_brake", "trail", "corr", "t", "t_entry", "t_exit", "v_end", "rel", "thr_rate", "corx", "corn", "steer_x", "gear_apex")}
            med["_s"], med["_e"] = c["start"], c["end"]
            dm_ = _dev(med, tr_ref[i], L)
            habit = _flags(dm_, sg, c, med, zm, fl) if dm_["t"] > noise_ms else {}
        for key, (val, zz) in flags.items():
            exp = _explained_ms(key, dv, tab_lap[i], L)
            # repeticion: en cuantas de las ultimas vueltas limpias aparece la misma causa en la misma curva
            rep = 0
            for tb in recent:
                dd = _dev(tb[i], tr_ref[i], L)
                if dd["t"] > noise_ms and key in _flags(dd, sg, c, tb[i], zm, fl):
                    rep += 1
            pts = 0; why = []
            if nc >= 5: pts += 2; why.append("%d vueltas limpias de comparacion" % nc)
            elif nc >= MIN_CLEAN: pts += 1; why.append("solo %d vueltas limpias (minimo recomendable 5)" % nc)
            else: why.append("menos de %d vueltas limpias: no se conoce tu variacion normal" % MIN_CLEAN)
            if known and zz >= 4: pts += 2; why.append("%.1f veces tu variacion normal" % zz)
            elif known and zz >= zm: pts += 1; why.append("%.1f veces tu variacion normal" % zz)
            elif not known: why.append("variacion normal sin medir: se usa solo el ruido del sensor")
            if key in habit: pts += 2; why.append("es tu costumbre: tu vuelta tipica ya esta fuera de tu variacion normal")
            if rep >= 2: pts += 2; why.append("se repite en %d de tus %d ultimas vueltas" % (rep, len(recent)))
            elif rep == 1: pts += 1; why.append("aparece tambien en 1 de tus ultimas vueltas")
            else: why.append("no se repite en tus vueltas anteriores")
            if lost >= 2 * noise_ms: pts += 1; why.append("el tiempo perdido es %.1f veces el ruido de la curva" % (lost / noise_ms))
            if exp is not None:
                if exp >= 0.25 * lost: pts += 1; why.append("explica unos %d ms de los %d perdidos" % (round(exp), round(lost)))
                else: pts -= 1; why.append("solo explica unos %d ms de los %d perdidos" % (round(exp), round(lost)))
            strict = True
            if key in ("brk_early", "brk_late"):
                # criterio de frenada: un punto de frenada distinto solo es fallo si la ENTRADA (hasta el vertice)
                # pierde tiempo por encima de tu ruido en esa fase, y la salida no lo compensa
                ent = tab_lap[i]["t_entry"] - tr_ref[i]["t_entry"]
                strict = ent > max(FLOOR_MS, zm * sg["te"])
                if strict:
                    why.append("la entrada hasta el vertice pierde %d ms, por encima de su ruido" % round(ent))
                else:
                    why.append("la entrada hasta el vertice no pierde tiempo sobre tu ruido (%d ms): frenar distinto puede ser un margen, no un fallo" % round(ent))
            if not ctx_ok: pts -= 2; why.append("la referencia tiene otro neumatico o clima")
            lvl = "alta" if pts >= 6 else "media" if pts >= 4 else "baja"
            if not ref_external and lvl == "alta":
                lvl = "media"
                why.append("la referencia sale de tus propias vueltas (tu mejor dia o tus mejores tramos): sola no basta para confirmar un fallo, compara con una vuelta importada")
            oneoff = rep == 0 and key not in habit
            if oneoff and lvl == "alta" and not (known and zz >= 4): lvl = "media"
            if not known and lvl == "alta": lvl = "media"
            classic = lvl
            if not strict: lvl = "baja"
            alerts.append({"strict": strict, "classic_level": classic, "cause": key, "text": CAUSES[key].format(v=val if isinstance(val, str) else round(val)), "z": round(zz, 1) if known else None,
                           "repeats": rep, "habit": key in habit, "level": lvl, "score": pts, "why": why, "explained_ms": None if exp is None else round(exp)})
        # una sola causa raiz: la de mayor evidencia; el resto se marca como efecto
        alerts.sort(key=lambda a: (a["cause"] in ("brk_early", "brk_late"), -LEVELS.index(a["level"]), -a["score"], -(a["z"] or 0)))
        for j, a in enumerate(alerts):
            a["root"] = (j == 0)
        dg = None
        if lost > -FLOOR_MS:
            dgs = diagnose(dv, sg, fl, zm, True)
            dgc = diagnose(dv, sg, fl, zm, False)
            base = dgs or dgc
            if base:
                rep_d = 0
                for tb in recent:
                    dd = _dev(tb[i], tr_ref[i], L); dd2 = diagnose(dd, sg, fl, zm, True)
                    if dd2 and dd2["code"] == base["code"]: rep_d += 1
                lvl_c, pc = diag_level(base["score"], rep_d, known, base["verdict"], ref_external)
                lvl_s = diag_level(dgs["score"], rep_d, known, dgs["verdict"], ref_external)[0] if dgs else "baja"
                if dgc and dgs is None: base = dgc
                dg = dict(base); dg.update({"title": DIAG_NAMES[base["code"]], "level": lvl_s if dgs else "baja", "classic_level": lvl_c, "repeats": rep_d,
                                            "strict": dgs is not None})
        ex = extras(dv, sg, zm, lost, noise_ms, nc, True, ref_external, known)
        for x in ex: x["classic_level"] = x["level"] if x["level"] != "baja" else ("media" if "sin " not in x["title"] and x["score"] >= 3 else "baja")
        status = "ok"
        if lost > noise_ms and not alerts: status = "sin_causa"
        elif alerts and alerts[0]["level"] == "baja": status = "posible_falsa_alarma"
        elif alerts: status = "alerta"
        res.append({"corner": c["n"], "lost_ms": round(lost, 1), "noise_ms": round(noise_ms, 1), "alerts": alerts, "diag": dg, "extras": ex,
                    "status": status, "sigma": {k: round(v, 2) for k, v in sg.items()}})
    chn = chains(res, corners, tab_lap, tr_ref, pool_tabs, L, Z_MIN + EXTREME.get(n_clean, 1.6), n_clean, all(r["sigma"]["t"] > 0 for r in res if r["status"] != "trazada_no_comparable"), ref_external, rl_, rb, mismatch, pool_spans)
    for ch in chn:   # una entrada lenta compensada por la salida y la recta no es un fallo
        if ch["kind"] == "recta_compensa":
            r0 = next(r for r in res if r["corner"] == ch["from"])
            for a in r0["alerts"]:
                if a["cause"] in ("brk_early", "brk_soft", "vmin"):
                    a["level"] = a["classic_level"] = "baja"; a["why"].append("compensado por la salida y la recta posterior (T%d)" % ch["from"])
            if r0["diag"] and r0["diag"]["code"] in ("entry", "early"):
                r0["diag"]["level"] = "baja"; r0["diag"]["why_extra"] = "compensado por la salida y la recta posterior"
    summary = {"chains": chn, "ref_external": ref_external, "n_clean": n_clean, "context_ok": ctx_ok, "enough": n_clean >= MIN_CLEAN,
               "level": "alta" if n_clean >= 5 else "media" if n_clean >= MIN_CLEAN else "baja"}
    return res, summary


def report_lines(res, summary, only_reliable=True):
    lines = []
    if summary["level"] == "baja":
        lines.append("Solo %d vueltas limpias de comparacion: los avisos son orientativos (con 3 o mas se mide tu variacion normal)." % summary["n_clean"])
    for r in res:
        if r["status"] == "trazada_no_comparable":
            lines.append("  Curva %d: trazada no comparable (posible recorte); sin consejo." % r["corner"])
    shown = [r for r in sorted(res, key=lambda r: -r["lost_ms"]) if r["alerts"] and r["lost_ms"] > 0]
    for r in shown:
        a0 = r["alerts"][0]
        if only_reliable and a0["level"] == "baja":
            continue
        lines.append("  Curva %d: pierdes %.3f s -> %s [confianza %s]" % (r["corner"], r["lost_ms"] / 1000, a0["text"], a0["level"]))
        lines.append("      " + "; ".join(a0["why"]))
    for r in sorted(res, key=lambda r: -r["lost_ms"]):
        for x in ([r["diag"]] if r.get("diag") else []) + r.get("extras", []):
            if x["level"] != "baja" or not only_reliable:
                lines.append("  Curva %d: %s [confianza %s]. %s" % (r["corner"], x["title"], x["level"], x["text"]))
    for ch in summary.get("chains", []):
        if ch["level"] != "baja" or not only_reliable:
            lines.append("  T%d-T%d: %s [confianza %s]" % (ch["from"], ch["to"], ch["text"], ch["level"]))
    hidden = sum(1 for r in shown if r["alerts"][0]["level"] == "baja")
    if only_reliable and hidden:
        lines.append("  (%d aviso(s) de confianza baja ocultos: parecen variacion normal tuya o ruido)" % hidden)
    if not shown and not lines:
        lines.append("Nada por encima de tu variacion normal.")
    return lines
