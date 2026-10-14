"""Dados de reprodução da partida inteira para o visualizador (cs2coach view).

frames.bin (zlib, int16 little-endian): para cada frame (a cada STEP ticks) e cada jogador,
FIELDS valores na ordem de `FIELD_NAMES`. Ausente = -32768.
`keys` = teclas apertadas (bits na ordem de parsing.KEY_NAMES), OR dos STEP ticks do frame
para não perder um toque de 1 tick (o counter-strafe dura 2 a 4 ticks).

meta.json: jogadores, rounds, kills, tiros, erros (primeiros tiros classificados), armas,
granadas (trajetória a cada STEP ticks + o ponto final) e efeitos (smoke, fogo, flash, HE).
"""

from __future__ import annotations

import zlib
from typing import Any

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, MS_PER_TICK, AnalysisConfig
from .detectors.movement import CATEGORIES, INACCURATE, LABELS
from .parsing import KEY_NAMES
from .weapons import WEAPONS, anim_kind, display_name

STEP = 2
FIELD_NAMES = ["x", "y", "z", "yaw100", "pitch100", "speed", "hp", "flags", "weapon", "keys"]
KEYS_WINDOW = 48   # ticks de teclas antes de cada erro (750 ms, a mesma janela do mini-gráfico)
FIELDS = len(FIELD_NAMES)
MISSING = -32768
SEVERITY = {"PARADO": "good", "COUNTER_STRAFE": "good", "PAROU_DEVAGAR": "warning",
            "ATIROU_CEDO": "critical", "EM_MOVIMENTO": "critical", "NO_AR": "critical"}


OPP_MAX_ANGLE = 45.0   # graus: inimigo mais longe que isso da mira não conta como "o adversário" do tiro


def pick_opponent(shooter: dict, enemies: list[dict], victim: str | None = None) -> str | None:
    """Adversário de um tiro (CS-37): a vítima do dano, se houve; senão o inimigo vivo mais perto da linha de mira
    (ângulo entre a mira e a cabeça, ≤ OPP_MAX_ANGLE). `shooter` = {X, Y, Z, pitch, yaw, duck}; `enemies` = mesma coisa
    + `player`. Pitch do CS: positivo = olhando para baixo."""
    if victim:
        return victim
    yaw, pitch = np.radians(shooter["yaw"]), np.radians(shooter["pitch"])
    aim = np.array([np.cos(pitch) * np.cos(yaw), np.cos(pitch) * np.sin(yaw), -np.sin(pitch)])
    eye = np.array([shooter["X"], shooter["Y"], shooter["Z"] + 64 - 18 * shooter.get("duck", 0.0)])
    best, best_ang = None, OPP_MAX_ANGLE
    for e in enemies:
        head = np.array([e["X"], e["Y"], e["Z"] + 64 - 18 * e.get("duck", 0.0)])
        v = head - eye
        n = np.linalg.norm(v)
        if n < 1e-3:
            continue
        ang = float(np.degrees(np.arccos(np.clip(np.dot(aim, v / n), -1.0, 1.0))))
        if ang < best_ang:
            best, best_ang = e["player"], ang
    return best


def _i16(a, scale=1.0):
    a = np.round(np.asarray(a, dtype=np.float64) * scale)
    return np.where(np.isfinite(a), np.clip(a, -32767, 32767), MISSING).astype(np.int16)


def build_playback(match, shots: pd.DataFrame, report: dict[str, Any],
                   cfg: AnalysisConfig = DEFAULT_CONFIG, duels: pd.DataFrame | None = None) -> tuple[dict, bytes]:
    tk = match.ticks
    tk = tk[tk["team"].isin([2, 3])]
    names = match.players.set_index("player")["name"].to_dict()
    # todos os jogadores que estiveram em T/CT, na ordem do placar
    order = list(match.players["player"]) + [p for p in tk["player"].unique() if p not in set(match.players["player"])]
    players = [p for p in order if p in set(tk["player"].unique())]
    pidx = {p: i for i, p in enumerate(players)}

    t0 = int(match.rounds["start"].min()) - 64 * 5 if match.rounds is not None and len(match.rounds) else int(tk["tick"].min())
    t0 = max(t0, int(tk["tick"].min()))
    t1 = int(tk["tick"].max())
    nf = (t1 - t0) // STEP + 1

    weapons = [str(w) for w in tk["weapon"].cat.categories] if hasattr(tk["weapon"], "cat") else sorted(tk["weapon"].dropna().astype(str).unique())
    widx = {w: i for i, w in enumerate(weapons)}

    sel = tk[(tk["tick"] >= t0) & ((tk["tick"] - t0) % STEP == 0)]
    fi = ((sel["tick"].to_numpy() - t0) // STEP).astype(np.int64)
    pi = sel["player"].map(pidx).to_numpy().astype(np.int64)
    data = np.full((nf, len(players), FIELDS), MISSING, dtype=np.int16)
    flags = (sel["alive"].to_numpy().astype(np.int16)
             | ((sel["team"].to_numpy() == 3).astype(np.int16) << 1)
             | (np.clip(np.round(sel["duck"].to_numpy() * 15), 0, 15).astype(np.int16) << 2))
    if "zoom" in sel:                                       # nível de zoom da luneta, bits 6–7 (CS-62)
        flags = flags | (np.clip(sel["zoom"].to_numpy(), 0, 3).astype(np.int16) << 6)
    if hasattr(sel["weapon"], "cat"):
        wcol = sel["weapon"].cat.codes.to_numpy()          # -1 = sem arma
    else:
        wcol = sel["weapon"].astype(str).map(lambda w: widx.get(w, -1)).to_numpy()
    cols = [_i16(sel["X"]), _i16(sel["Y"]), _i16(sel["Z"]), _i16(sel["yaw"], 100), _i16(sel["pitch"], 100),
            _i16(sel["speed"]), _i16(sel["health"]), flags, wcol.astype(np.int16)]
    for k, c in enumerate(cols):
        data[fi, pi, k] = c
    has_keys = "keys" in tk
    kf = FIELD_NAMES.index("keys")
    if has_keys:
        allk = tk[tk["tick"] >= t0]
        acc = np.zeros((nf, len(players)), dtype=np.uint16)
        np.bitwise_or.at(acc, (((allk["tick"].to_numpy() - t0) // STEP).astype(np.int64),
                               allk["player"].map(pidx).to_numpy().astype(np.int64)),
                         allk["keys"].to_numpy().astype(np.uint16))
        present = data[:, :, 0] != MISSING
        data[:, :, kf] = np.where(present, acc.astype(np.int16), MISSING)
    frames = zlib.compress(data.astype("<i2").tobytes(), 6)

    # ---- eventos
    def pid(k):
        return pidx.get(k, -1)

    kills = [{"t": int(r.tick), "a": pid(r.attacker), "v": pid(r.victim), "w": str(r.weapon), "hs": bool(r.headshot)}
             for r in match.deaths.itertuples(index=False) if r.tick >= t0]
    # vítima de cada tiro (CS-60): o player_hurt sai no mesmo tick do tiro; o traçante termina nela
    # e se pegou na cabeça (CS-61: hitmarker diferente)
    hit_of = {}
    for r in match.hurts.itertuples(index=False):
        hit_of.setdefault((int(r.tick), r.attacker), (r.victim, str(getattr(r, "hitgroup", "")).lower() == "head"))
    shot_ev = []
    for r in match.shots.itertuples(index=False):
        if r.tick < t0:
            continue
        v, head = hit_of.get((int(r.tick), r.player), (None, False))
        shot_ev.append([int(r.tick), pid(r.player), pid(v), int(head and pid(v) >= 0)])

    focus = [p["player"] for p in report["players"]]
    # erros de todos os jogadores (CS-54): o visualizador mostra os do jogador que você está vendo; o ★ é o `focus`
    from .analysis import worst_moments
    worst = {p: [m["tick"] for m in worst_moments(g, cfg)] for p, g in shots.groupby("player")}
    first = shots[shots["first_shot"] & shots["player"].isin(pidx)].sort_values("tick")
    key_series = {}
    if has_keys:  # teclas tick a tick (sem o OR dos frames) de quem tem erro listado
        for p, g in tk[tk["player"].isin(set(first["player"]))].groupby("player"):
            lo = int(g["tick"].min())
            arr = np.zeros(int(g["tick"].max()) - lo + 1, dtype=np.int64)
            arr[g["tick"].to_numpy() - lo] = g["keys"].to_numpy()
            key_series[p] = (lo, arr)

    def keys_before(p, t):
        if p not in key_series:
            return None
        lo, arr = key_series[p]
        idx = np.arange(t - KEYS_WINDOW, t + 1) - lo
        ok = (idx >= 0) & (idx < len(arr))
        return np.where(ok, arr[np.clip(idx, 0, len(arr) - 1)], 0).tolist()

    # adversário de cada erro (CS-37): vítima do dano no mesmo tick ou o inimigo vivo mais perto da mira.
    # "Vivo" vem do tick anterior: num tiro que mata, a vítima já aparece morta no próprio tick.
    hurt_victim = {}
    for h in match.hurts.itertuples(index=False):
        hurt_victim.setdefault((h.attacker, int(h.tick)), h.victim)
    need = set(first["tick"].astype(int)) | set(first["tick"].astype(int) - 1)
    snap = {t: g for t, g in tk[tk["tick"].isin(need)].groupby("tick")}

    def opponent(r):
        t = int(r.tick)
        now, before = snap.get(t), snap.get(t - 1)
        if now is None or before is None:
            return -1
        me = now[now["player"] == r.player]
        if me.empty:
            return -1
        me = me.iloc[0]
        alive_before = set(before.loc[before["alive"].astype(bool), "player"])
        foes = now[(now["team"] != me["team"]) & now["player"].isin(alive_before)]
        enemies = [{"player": e.player, "X": e.X, "Y": e.Y, "Z": e.Z, "duck": float(getattr(e, "duck", 0.0) or 0.0)}
                   for e in foes.itertuples(index=False)]
        shooter = {"X": me["X"], "Y": me["Y"], "Z": me["Z"], "pitch": me["pitch"], "yaw": me["yaw"],
                   "duck": float(me["duck"]) if "duck" in me else 0.0}
        return pid(pick_opponent(shooter, enemies, hurt_victim.get((r.player, t)))) if enemies or (r.player, t) in hurt_victim else -1

    mistakes = []
    for r in first.itertuples(index=False):
        mistakes.append({
            "t": int(r.tick), "p": pid(r.player), "round": int(r.round), "cat": r.category,
            "sev": SEVERITY[r.category], "label": LABELS[r.category],
            "weapon": display_name(r.weapon), "speed": round(float(r.speed)),
            "acc": int(np.floor(r.accurate_speed)), "max": round(float(r.max_speed)),
            "hit": bool(r.hit), "dmg": int(r.damage), "hs": bool(r.headshot_hit), "died": bool(r.died_after),
            "stop_ms": None if pd.isna(r.stop_ticks) else round(r.stop_ticks * MS_PER_TICK),
            "wait_ms": None if pd.isna(r.wait_ticks) else round(r.wait_ticks * MS_PER_TICK),
            "worst": int(r.tick) in set(worst.get(r.player, [])),
            "keys": keys_before(r.player, int(r.tick)),
            "opp": opponent(r),
        })

    grenades, effects = grenade_events(match, t0, pidx)

    rounds = [] if match.rounds is None else [
        {"n": int(r.round), "start": int(r.start), "end": int(r.end), "winner": int(r.winner)}
        for r in match.rounds.itertuples(index=False)]

    speeds_by_weapon = {}
    for key, info in WEAPONS.items():
        speeds_by_weapon[info.name] = info.max_speed
    meta = {
        "map": match.map_name, "file": match.meta.get("file"),
        "tick0": t0, "tick1": t1, "step": STEP, "frames": nf, "fields": FIELD_NAMES,
        "players": [{"key": p, "name": names.get(p, p.replace("BOT:", "")), "focus": p in focus} for p in players],
        "focus": [pid(p) for p in focus],
        "weapons": weapons,
        "weapon_max_speed": {w: speeds_by_weapon.get(w) for w in weapons},
        "weapon_kind": {w: anim_kind(w) for w in weapons},      # animação do agente (CS-29)
        "accurate_ratio": cfg.accurate_speed_ratio,
        "rounds": rounds, "kills": kills, "shots": shot_ev,
        "mistakes": mistakes, "categories": CATEGORIES, "labels": LABELS,
        "inaccurate": sorted(INACCURATE),
        "has_keys": has_keys, "key_names": KEY_NAMES, "keys_window": KEYS_WINDOW,
        "keys_source": (match.meta.get("keys_source") or "demo") if has_keys else None,   # "demo" | "estimado" (CS-27)
        "grenades": grenades, "effects": effects,
        "bombs": [] if getattr(match, "bombs", None) is None else [
            {"t": int(b.tick), "type": b.type, "p": pid(b.player)}
            for b in match.bombs.itertuples(index=False) if b.tick >= t0],
        "duels": None if duels is None else duel_events(duels, pid),
    }
    if meta["duels"]:                                   # erro → duelo em que caiu (CS-45)
        for m in mistakes:
            m["duel"] = mistake_duel(meta["duels"], m["p"], m["t"], m["opp"])
    add_ghosts(mistakes, first, tk, meta["duels"])
    return meta, frames


GHOST_CATS = {"EM_MOVIMENTO", "ATIROU_CEDO", "PAROU_DEVAGAR"}
GHOST_FALLBACK = 16    # ticks (250 ms) antes do clique quando não há duelo nem parada medida
GHOST_MAX_BEFORE = 128  # só usa o "viu o adversário" se foi até 2 s antes do clique


def add_ghosts(mistakes: list[dict], first: pd.DataFrame, tk: pd.DataFrame, duels: list[dict] | None) -> None:
    """`mistakes[].ghost` (CS-46): o counter-strafe simulado (`ghost.ghost_track`) nos erros de movimento.

    Começa no tick em que o jogador viu o adversário (CS-45), se foi até 2 s antes do clique; senão, nas paradas
    lentas, no último tick "correndo" (`stop_ticks` + `wait_ticks` do movement.py); senão, 250 ms antes do clique.
    `opp_shot` = 1º tiro do adversário no duelo (tick absoluto) ou None."""
    from .ghost import ghost_track
    want = [(m, r) for m, r in zip(mistakes, first.itertuples(index=False)) if m["cat"] in GHOST_CATS]
    if not want:
        return
    cols = ["tick", "X", "Y", "Z", "speed"]
    track = {p: g.set_index("tick")[cols[1:]] for p, g in tk[tk["player"].isin({r.player for _, r in want})][cols + ["player"]]
             .groupby("player")}
    for m, r in want:
        d = duels[m["duel"]] if duels and m.get("duel") is not None else None
        side = None if d is None else ("a" if d["a"] == m["p"] else "b")
        saw = None if d is None else d[f"{side}_saw"]
        if saw is not None and m["t"] - GHOST_MAX_BEFORE <= saw < m["t"]:
            t0, src = int(saw), "viu"
        elif m["cat"] == "PAROU_DEVAGAR" and not (pd.isna(r.stop_ticks) or pd.isna(r.wait_ticks)):
            t0, src = int(r.tick - r.wait_ticks - r.stop_ticks), "parada"
        else:
            t0, src = m["t"] - GHOST_FALLBACK, "antes"
        g = track.get(r.player)
        if g is None or t0 not in g.index or (t0 - 1) not in g.index:
            continue
        a, b = g.loc[t0 - 1], g.loc[t0]
        gh = ghost_track((a.X, b.X), (a.Y, b.Y), b.Z, b.speed, m["max"], m["acc"], t0, m["t"])
        gh["from"] = src
        gh["opp_shot"] = None if d is None else d["b_shot" if side == "a" else "a_shot"]
        m["ghost"] = gh


def duel_events(duels: pd.DataFrame, pid) -> list[dict]:
    """Duelos (CS-19) para o meta.json (CS-51): jogadores por índice; `first`/`winner` = −1 quando não houver;
    `a_shot`/`b_shot` = 1º tiro de cada um no duelo (ou None). CS-45: `*_saw` (tick em que viu o outro), `*_react` e
    `*_exp` (ms), `*_yaw`/`*_pitch` (erro da mira até a cabeça do outro, graus; pitch positivo = mira abaixo)."""
    who = lambda k: pid(k) if k else -1
    num = lambda v, f=int: None if v is None or pd.isna(v) else f(v)
    out = []
    for d in duels.itertuples(index=False):
        e = {"round": int(d.round), "t0": int(d.start), "t1": int(d.end), "a": pid(d.a), "b": pid(d.b),
             "first": who(d.first_seen_by), "winner": who(d.winner), "a_shot": num(d.a_first_shot_tick),
             "b_shot": num(d.b_first_shot_tick), "dist": int(d.distance)}
        for s in "ab":
            e[f"{s}_saw"] = num(getattr(d, f"{s}_saw_tick", None))
            e[f"{s}_react"] = num(getattr(d, f"{s}_reaction_ms", None))
            e[f"{s}_exp"] = num(getattr(d, f"{s}_exposed_ms", None))
            e[f"{s}_yaw"] = num(getattr(d, f"{s}_aim_yaw_deg", None), float)
            e[f"{s}_pitch"] = num(getattr(d, f"{s}_aim_pitch_deg", None), float)
        out.append(e)
    return out


def mistake_duel(duels: list[dict], p: int, t: int, opp: int) -> int | None:
    """Índice do duelo (em `duel_events`) em que caiu o tiro do jogador `p` no tick `t`; havendo mais de um, o
    contra `opp` (o adversário do erro), senão o que começou por último."""
    cand = [i for i, d in enumerate(duels) if p in (d["a"], d["b"]) and d["t0"] - 2 <= t <= d["t1"]]
    if not cand:
        return None
    same = [i for i in cand if opp in (duels[i]["a"], duels[i]["b"])]
    return max(same or cand, key=lambda i: duels[i]["t0"])


def grenade_events(match, t0: int, pidx: dict) -> tuple[list, list]:
    """Granadas e efeitos para o meta.json.

    grenades: {type, p, team, t0, t1, path}; path = [x, y, z, ...] em u inteiras, um ponto a cada STEP
              ticks a partir de t0 e o último ponto exatamente em t1 (onde pousou/estourou).
    effects:  {type, t0, t1, x, y, z, p}.
    """
    out_g, out_e = [], []
    g, paths = match.grenades, match.grenade_paths
    if g is not None and not g.empty and paths is not None and not paths.empty:
        by_id = {k: d for k, d in paths.sort_values("tick").groupby("id")}
        for r in g[g["end"] >= t0].itertuples(index=False):
            d = by_id.get(r.id)
            if d is None or d.empty:
                continue
            rel = d["tick"].to_numpy() - int(r.start)
            keep = (rel % STEP == 0) | (d["tick"].to_numpy() == int(r.end))
            pts = np.round(d.loc[keep, ["X", "Y", "Z"]].to_numpy(np.float64)).astype(int)
            out_g.append({"type": r.type, "p": pidx.get(r.player, -1), "team": int(r.team),
                          "t0": int(r.start), "t1": int(r.end), "path": pts.ravel().tolist()})
    e = match.effects
    if e is not None and not e.empty:
        for r in e[e["end"] >= t0].itertuples(index=False):
            out_e.append({"type": r.type, "t0": int(r.start), "t1": int(r.end),
                          "x": round(float(r.X)), "y": round(float(r.Y)), "z": round(float(r.Z)),
                          "p": pidx.get(r.player, -1)})
    return out_g, out_e
