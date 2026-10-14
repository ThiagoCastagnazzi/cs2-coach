"""Leitura da demo (.dem) e normalização em tabelas.

É a ÚNICA parte do projeto que conhece o demoparser2. Todo o resto trabalha
com os DataFrames de `MatchData`, o que deixa os detectores testáveis com
dados sintéticos (ver tests/).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .keys_estimate import estimate_keys
from .weapons import WEAPONS, is_gun

# Teclas que o visualizador mostra. Ordem = bit na coluna `keys` (uint16) de MatchData.ticks.
# Valor = bit no bitfield `buttons` do demoparser2 (src/parser/src/maps.rs → BUTTONMAP).
# Conferido na demo de teste: W → velocidade para frente, A → para a esquerda, Shift → ~70 u/s.
KEY_NAMES = ["W", "A", "S", "D", "JUMP", "DUCK", "WALK", "FIRE", "M2", "RELOAD", "USE"]
_BUTTON_BITS = [3, 9, 4, 10, 1, 2, 16, 0, 11, 13, 5]


def buttons_to_keys(buttons) -> np.ndarray:
    """Bitfield `buttons` (u64 do demoparser2; NaN = sem dado) → uint16 compacto na ordem de KEY_NAMES."""
    b = np.nan_to_num(np.asarray(buttons, dtype=np.float64), nan=0).astype(np.uint64)
    out = np.zeros(b.shape, dtype=np.uint16)
    for i, bit in enumerate(_BUTTON_BITS):
        out |= (((b >> np.uint64(bit)) & np.uint64(1)).astype(np.uint16) << np.uint16(i))
    return out


# Granadas (CS-13). Classe do projétil no parse_grenades → tipo curto. Molotov e incendiária
# usam a mesma classe de projétil no CS2.
PROJECTILE_TYPES = {"CSmokeGrenadeProjectile": "smoke", "CFlashbangProjectile": "flash",
                    "CHEGrenadeProjectile": "he", "CMolotovProjectile": "molotov",
                    "CDecoyProjectile": "decoy"}
# Duração quando o evento de fim não aparece (o round acabou antes). Medido na demo de teste:
# smokegrenade_detonate → _expired = 1411 ticks (~22 s, já com o fade); inferno = 449 ticks (~7 s).
SMOKE_TICKS = 1411
INFERNO_TICKS = 449
GRENADE_EVENTS = ["smokegrenade_detonate", "smokegrenade_expired", "inferno_startburn", "inferno_expire",
                  "inferno_extinguish", "flashbang_detonate", "hegrenade_detonate"]

BOMB_EVENTS = {"bomb_planted": "planted", "bomb_defused": "defused", "bomb_exploded": "exploded"}

GUN_HURT_EXCLUDE = {"inferno", "hegrenade", "molotov", "incgrenade", "flashbang",
                    "smokegrenade", "decoy", "world", "planted_c4", "knife", "taser"}


@dataclass
class MatchData:
    """Tudo que os detectores precisam, já normalizado.

    shots:  um tiro por linha (só armas de fogo)
            tick, round, player, name, team, weapon, scoped, airborne, ducking, speed
    hurts:  dano causado por armas de fogo
            tick, attacker, victim, weapon, hitgroup, dmg_health
    deaths: tick, victim, attacker, weapon, headshot
    speeds: velocidade horizontal por tick e por jogador
            tick, player, speed
    ticks:  estado completo por tick e por jogador (usado no mapa 3D / replay / visualizador)
            tick, player, X, Y, Z, pitch, yaw, speed, alive, team, health, duck (0..1), weapon,
            keys (uint16, bits na ordem de KEY_NAMES): de `buttons` quando a demo grava; senão estimadas
            (keys_estimate.py, CS-27). A origem fica em `meta["keys_source"]` = "demo" | "estimado"
    rounds: um round por linha: round, start (fim do freeze), end, winner (2=T, 3=CT)
    grenades:      um lançamento por linha: id, type (smoke/flash/he/molotov/decoy), player, team,
                   start (saiu da mão), end (último tick em que o projétil se moveu = pousou/estourou)
    grenade_paths: trajetória: id, tick, X, Y, Z (de start a end, tick a tick)
    effects:       nuvens e estouros: type (smoke/fire/flash/he), start, end, X, Y, Z, player
                   (flash e he: start = end = tick do estouro)
    bombs:  tick, type (planted/defused/exploded), player (quem plantou/desarmou; no "exploded", quem plantou)
    """

    map_name: str
    shots: pd.DataFrame
    hurts: pd.DataFrame
    deaths: pd.DataFrame
    speeds: pd.DataFrame
    players: pd.DataFrame
    meta: dict = field(default_factory=dict)
    ticks: pd.DataFrame | None = None
    rounds: pd.DataFrame | None = None
    grenades: pd.DataFrame | None = None
    grenade_paths: pd.DataFrame | None = None
    effects: pd.DataFrame | None = None
    bombs: pd.DataFrame | None = None


def _player_key(steamid, name) -> str:
    """Identificador estável do jogador. Bots têm steamid 0/vazio."""
    sid = "" if steamid is None or (isinstance(steamid, float) and np.isnan(steamid)) else str(steamid)
    if sid in ("", "0", "None", "nan"):
        return f"BOT:{name}"
    return sid


def _keys(steamids: pd.Series, names: pd.Series) -> pd.Series:
    """Vetorizado: calcula a chave uma vez por par (steamid, nick) único."""
    pairs = pd.DataFrame({"s": steamids.astype(str), "n": names.astype(str)})
    uniq = pairs.drop_duplicates()
    uniq = uniq.assign(k=[_player_key(s, n) for s, n in zip(uniq["s"], uniq["n"])])
    return pairs.merge(uniq, on=["s", "n"], how="left")["k"].set_axis(steamids.index)


def load_demo(path: str | Path, include_warmup: bool = False) -> MatchData:
    from demoparser2 import DemoParser  # import tardio: testes não precisam dele

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Demo não encontrada: {path}")

    parser = DemoParser(str(path))
    header = parser.parse_header()

    # Uma única passada pela demo para os três eventos (parse_event 3x lê a demo 3x).
    events = dict(parser.parse_events(
        ["weapon_fire", "player_hurt", "player_death", "round_start", "round_freeze_end", "round_end"]
        + GRENADE_EVENTS + list(BOMB_EVENTS),
        player=["velocity_X", "velocity_Y", "is_scoped", "is_airborne", "ducking", "team_num"],
        other=["total_rounds_played", "is_warmup_period"],
    ))

    def no_warmup(df: pd.DataFrame) -> pd.DataFrame:
        if include_warmup or df.empty or "is_warmup_period" not in df:
            return df
        return df[df["is_warmup_period"] != True]  # noqa: E712 (pode vir NaN)

    # --- Tiros -----------------------------------------------------------
    wf = no_warmup(events.get("weapon_fire", pd.DataFrame()))
    if wf.empty:
        raise ValueError("A demo não tem eventos de tiro (weapon_fire).")
    wf = wf[wf["weapon"].map(is_gun)]

    shots = pd.DataFrame({
        "tick": wf["tick"].astype(int),
        "round": wf["total_rounds_played"].fillna(0).astype(int) + 1,
        "player": _keys(wf["user_steamid"], wf["user_name"]),
        "name": wf["user_name"],
        "team": wf.get("user_team_num", pd.Series(0, index=wf.index)).fillna(0).astype(int),
        "weapon": wf["weapon"],
        "scoped": wf["user_is_scoped"].fillna(False).astype(bool),
        "airborne": wf["user_is_airborne"].fillna(False).astype(bool),
        "ducking": wf["user_ducking"].fillna(False).astype(bool),
        "speed": np.hypot(wf["user_velocity_X"].fillna(0), wf["user_velocity_Y"].fillna(0)),
    }).sort_values(["player", "tick"]).reset_index(drop=True)

    # --- Dano --------------------------------------------------------------
    ph = no_warmup(events["player_hurt"])
    ph = ph[ph["attacker_steamid"].notna() & ~ph["weapon"].isin(GUN_HURT_EXCLUDE)]
    hurts = pd.DataFrame({
        "tick": ph["tick"].astype(int),
        "attacker": _keys(ph["attacker_steamid"], ph["attacker_name"]),
        "victim": _keys(ph["user_steamid"], ph["user_name"]),
        "weapon": ph["weapon"],
        "hitgroup": ph["hitgroup"],
        "dmg_health": ph["dmg_health"],
    })

    # --- Mortes ------------------------------------------------------------
    pdth = no_warmup(events["player_death"])
    deaths = pd.DataFrame({
        "tick": pdth["tick"].astype(int),
        "victim": _keys(pdth["user_steamid"], pdth["user_name"]),
        "attacker": _keys(pdth["attacker_steamid"], pdth["attacker_name"]),
        "weapon": pdth["weapon"],
        "headshot": pdth["headshot"].fillna(False).astype(bool),
    })

    # --- Estado por tick (velocidade, posição, mira) ----------------------
    props = ["X", "Y", "Z", "pitch", "yaw", "velocity_X", "velocity_Y",
             "is_alive", "team_num", "health", "duck_amount", "active_weapon_name"]
    # para estimar as teclas quando a demo não grava `buttons` (FACEIT): queda/pulo, agachar pedido, aperto de pulo
    extra = ["buttons", "velocity_Z", "is_airborne", DESIRES_DUCK, JUMP_PRESS,
             "is_scoped", "zoom_lvl"]                     # scope na visão do jogador (CS-62)
    try:
        tk = parser.parse_ticks(props + extra)
    except Exception:  # demo antiga/sem alguma prop: segue sem as teclas
        tk = parser.parse_ticks(props)
    keys, keys_source = _ticks_keys(tk, events.get("weapon_fire"))
    ticks = pd.DataFrame({
        "tick": tk["tick"].astype(int),
        "player": _keys(tk["steamid"], tk["name"]),
        "X": tk["X"], "Y": tk["Y"], "Z": tk["Z"],
        "pitch": tk["pitch"], "yaw": tk["yaw"],
        "speed": np.hypot(tk["velocity_X"].fillna(0), tk["velocity_Y"].fillna(0)).astype("float32"),
        "alive": tk["is_alive"].fillna(False).astype(bool),
        "team": tk["team_num"].fillna(0).astype(int),
        "health": tk["health"].fillna(0).astype("int16"),
        "duck": (tk["duck_amount"] if "duck_amount" in tk else 0.0).fillna(0).astype("float32"),
        "weapon": tk["active_weapon_name"].astype("category"),
        **({"keys": keys} if keys is not None else {}),
        **({"zoom": _zoom(tk)} if "is_scoped" in tk else {}),
    }).sort_values(["player", "tick"]).reset_index(drop=True)
    speeds = ticks[["tick", "player", "speed"]]

    rounds = _rounds(events)

    try:
        raw_gren = parser.parse_grenades()
    except Exception:  # demo antiga/corrompida: segue sem granadas
        raw_gren = pd.DataFrame()
    grenades, grenade_paths, effects = build_grenades(
        raw_gren, {k: no_warmup(events[k]) for k in GRENADE_EVENTS + ["round_start"] if k in events}, ticks)

    bombs = build_bombs({k: no_warmup(events[k]) for k in BOMB_EVENTS if k in events})

    players = (
        shots.groupby("player")
        .agg(name=("name", "last"), team=("team", "last"), shots=("tick", "size"))
        .reset_index()
        .sort_values("shots", ascending=False)
    )

    return MatchData(
        map_name=header.get("map_name", "?"),
        shots=shots,
        hurts=hurts,
        deaths=deaths,
        speeds=speeds,
        players=players,
        meta={"file": path.name, "server": header.get("server_name", ""), "keys_source": keys_source},
        ticks=ticks,
        rounds=rounds,
        grenades=grenades,
        grenade_paths=grenade_paths,
        effects=effects,
        bombs=bombs,
    )


DESIRES_DUCK = "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck"
JUMP_PRESS = "CCSPlayerPawn.CCSPlayer_MovementServices.m_nLastActualJumpPressTick"


def _zoom(tk: pd.DataFrame) -> np.ndarray:
    """Nível de zoom por tick (CS-62): 0 = sem mirar, 1/2 = `zoom_lvl` (AWP/SSG têm 2; AUG/SG 553 só 1, sem
    `zoom_lvl` → 1)."""
    scoped = tk["is_scoped"].fillna(False).astype(bool).to_numpy()
    lvl = tk["zoom_lvl"].fillna(1).to_numpy() if "zoom_lvl" in tk else np.ones(len(tk))
    return np.where(scoped, np.clip(lvl, 1, 2), 0).astype("int8")


def _ticks_keys(tk: pd.DataFrame, weapon_fire: pd.DataFrame | None) -> tuple[np.ndarray | None, str | None]:
    """Teclas por linha de `tk`: do `buttons` quando a demo grava; senão estimadas (CS-27). (None, None) = sem dado."""
    if "buttons" in tk and tk["buttons"].notna().any():
        return buttons_to_keys(tk["buttons"]), "demo"
    if not {"velocity_X", "velocity_Y", "yaw"} <= set(tk.columns):
        return None, None
    df = pd.DataFrame({
        "player": _keys(tk["steamid"], tk["name"]),
        "tick": tk["tick"].astype(int),
        "vx": tk["velocity_X"], "vy": tk["velocity_Y"], "yaw": tk["yaw"],
        "alive": tk["is_alive"].fillna(False).astype(bool),
        **({"vz": tk["velocity_Z"]} if "velocity_Z" in tk else {}),
        **({"airborne": tk["is_airborne"]} if "is_airborne" in tk else {}),
        **({"duck": tk["duck_amount"]} if "duck_amount" in tk else {}),
        **({"duck_wish": tk[DESIRES_DUCK]} if DESIRES_DUCK in tk else {}),
        **({"jump_press": tk[JUMP_PRESS]} if JUMP_PRESS in tk else {}),
        "weapon": tk["active_weapon_name"],
    })
    fire = None
    if weapon_fire is not None and not weapon_fire.empty:
        fire = pd.DataFrame({"player": _keys(weapon_fire["user_steamid"], weapon_fire["user_name"]),
                             "tick": weapon_fire["tick"].astype(int)})
    wmax = {w.name: w.max_speed for w in WEAPONS.values()}
    return estimate_keys(df, fire, wmax), "estimado"


def build_bombs(events: dict) -> pd.DataFrame:
    """Eventos da bomba → tick, type (planted/defused/exploded), player. O `site` do evento é o índice da entidade
    do bombsite (ex.: 184/185 na Mirage), não "A"/"B", então não entra."""
    rows = []
    for name, kind in BOMB_EVENTS.items():
        df = events.get(name)
        if df is None or df.empty:
            continue
        sid = df["user_steamid"] if "user_steamid" in df else pd.Series(None, index=df.index)
        nm = df["user_name"] if "user_name" in df else pd.Series("", index=df.index)
        keys = _keys(sid, nm)
        for t, k in zip(df["tick"].astype(int), keys):
            rows.append({"tick": int(t), "type": kind, "player": k})
    return pd.DataFrame(rows, columns=["tick", "type", "player"]).sort_values("tick").reset_index(drop=True)


def build_grenades(raw: pd.DataFrame, events: dict, ticks: pd.DataFrame | None = None):
    """Saída do `parse_grenades` + eventos de granada → (grenades, grenade_paths, effects).

    - O `parse_grenades` traz uma linha por tick e por entidade, inclusive a granada na mão
      (sem posição). Só os projéteis (`*Projectile`) interessam.
    - O id de entidade é reutilizado ao longo da partida: um buraco de > 1 tick (ou troca de classe)
      começa um lançamento novo.
    - A smoke continua existindo parada enquanto a fumaça dura: a trajetória é cortada no último tick
      em que o projétil se moveu (> 0,5 u). Na demo de teste isso fica 1–15 ticks antes do detonate.
    - O time de quem jogou vem de `ticks` no tick do lançamento (o time troca no intervalo).
    """
    g_cols = ["id", "type", "player", "team", "start", "end"]
    p_cols = ["id", "tick", "X", "Y", "Z"]
    e_cols = ["type", "start", "end", "X", "Y", "Z", "player"]
    grenades, paths = pd.DataFrame(columns=g_cols), pd.DataFrame(columns=p_cols)

    if raw is not None and not raw.empty:
        g = raw[raw["grenade_type"].isin(PROJECTILE_TYPES.keys())].dropna(subset=["x", "y", "z"])
        g = g.sort_values(["grenade_entity_id", "tick"]).reset_index(drop=True)
    else:
        g = pd.DataFrame()
    if not g.empty:
        new = ((g["grenade_entity_id"].diff() != 0) | (g["tick"].diff() != 1)
               | (g["grenade_type"] != g["grenade_type"].shift()))
        g["throw"] = new.cumsum() - 1
        xyz = g[["x", "y", "z"]].to_numpy(np.float64)
        step = np.r_[np.inf, np.linalg.norm(np.diff(xyz, axis=0), axis=1)]
        moved = (step > 0.5) & ~new.to_numpy()        # 1º tick de cada lançamento não conta como movimento
        g["moved"] = moved
        start = g.groupby("throw")["tick"].min()
        last_move = g[g["moved"]].groupby("throw")["tick"].max()
        end = last_move.reindex(start.index).fillna(start).astype(int)
        first = g.groupby("throw").first()
        grenades = pd.DataFrame({
            "id": start.index.astype(int),
            "type": first["grenade_type"].map(PROJECTILE_TYPES).to_numpy(),
            "player": _keys(first["steamid"], first["name"]).to_numpy(),
            "start": start.to_numpy().astype(int),
            "end": end.to_numpy(),
        })
        g = g[g["tick"] <= g["throw"].map(end)]
        paths = pd.DataFrame({"id": g["throw"].astype(int), "tick": g["tick"].astype(int),
                              "X": g["x"].astype("float32"), "Y": g["y"].astype("float32"),
                              "Z": g["z"].astype("float32")}).reset_index(drop=True)
        if ticks is not None and not ticks.empty:
            tm = ticks[["tick", "player", "team"]].rename(columns={"tick": "start"})
            grenades = grenades.merge(tm.drop_duplicates(["start", "player"]), on=["start", "player"], how="left")
        grenades["team"] = grenades.get("team", pd.Series(0, index=grenades.index)).fillna(0).astype(int)
        grenades = grenades[g_cols].sort_values("start").reset_index(drop=True)

    # ---- efeitos (eventos)
    rs = events.get("round_start")
    restarts = np.sort(rs["tick"].to_numpy()) if rs is not None and not rs.empty else np.array([], int)

    def pair(start_ev, end_evs, kind, default_len):
        st = events.get(start_ev)
        if st is None or st.empty:
            return []
        en = [events[e][["tick", "entityid"]] for e in end_evs if events.get(e) is not None and not events[e].empty]
        en = pd.concat(en).sort_values("tick") if en else pd.DataFrame(columns=["tick", "entityid"])
        rows = []
        for r in st.sort_values("tick").itertuples(index=False):
            # o id de entidade é reutilizado: só vale um fim dentro da duração normal (+ 1 s de folga)
            m = en[(en["entityid"] == r.entityid) & (en["tick"] >= r.tick) & (en["tick"] <= r.tick + default_len + 64)]
            if len(m):
                end = int(m["tick"].iloc[0])
            else:   # sem fim: some no reinício do round seguinte
                nxt = restarts[restarts > r.tick]
                end = int(min(r.tick + default_len, nxt[0] if len(nxt) else r.tick + default_len))
            rows.append((kind, int(r.tick), end, r.x, r.y, r.z, _player_key(r.user_steamid, r.user_name)))
        return rows

    rows = pair("smokegrenade_detonate", ["smokegrenade_expired"], "smoke", SMOKE_TICKS)
    rows += pair("inferno_startburn", ["inferno_expire", "inferno_extinguish"], "fire", INFERNO_TICKS)
    for ev, kind in (("flashbang_detonate", "flash"), ("hegrenade_detonate", "he")):
        d = events.get(ev)
        if d is not None and not d.empty:
            rows += [(kind, int(r.tick), int(r.tick), r.x, r.y, r.z, _player_key(r.user_steamid, r.user_name))
                     for r in d.itertuples(index=False)]
    effects = pd.DataFrame(rows, columns=e_cols).sort_values(["start", "type"]).reset_index(drop=True)
    return grenades, paths, effects


def _rounds(events: dict) -> pd.DataFrame:
    """Início (fim do freeze time), fim e vencedor de cada round.

    Robusto a demos com reinícios no aquecimento e a versões que contam `total_rounds_played`
    de jeitos diferentes: o round n começa no ÚLTIMO round_freeze_end com total_rounds_played = n-1,
    e termina no primeiro round_end depois disso.
    """
    def clean(name):
        df = events.get(name)
        if df is None or df.empty:
            return pd.DataFrame(columns=["tick", "total_rounds_played"])
        if "is_warmup_period" in df:
            df = df[df["is_warmup_period"] != True]  # noqa: E712
        return df.sort_values("tick")

    fz = clean("round_freeze_end")
    if fz.empty:
        fz = clean("round_start")
    ends = clean("round_end")
    starts = fz.groupby(fz["total_rounds_played"].fillna(0).astype(int))["tick"].max()
    end_ticks = ends["tick"].to_numpy()

    def norm_winner(w):
        w = str(w).strip().upper()
        return {"2": 2, "T": 2, "TERRORIST": 2, "3": 3, "CT": 3}.get(w, 0)

    rows = []
    items = sorted(starts.items())
    for k, (trp, st) in enumerate(items):
        nxt = items[k + 1][1] if k + 1 < len(items) else None
        cand = ends[(ends["tick"] > st) & ((ends["tick"] <= nxt) if nxt is not None else True)]
        end = int(cand["tick"].iloc[0]) if len(cand) else -1
        win = norm_winner(cand["winner"].iloc[0]) if len(cand) and "winner" in cand else 0
        rows.append({"round": int(trp) + 1, "start": int(st), "end": end, "winner": win})
    return pd.DataFrame(rows, columns=["round", "start", "end", "winner"])


def list_players(path: str | Path) -> tuple[str, pd.DataFrame]:
    """Versão rápida para o comando `players`: lê só os tiros, sem o estado por tick."""
    from demoparser2 import DemoParser

    parser = DemoParser(str(path))
    wf = parser.parse_event("weapon_fire", player=["team_num"], other=["is_warmup_period"])
    wf = wf[(wf["is_warmup_period"] != True) & wf["weapon"].map(is_gun)]  # noqa: E712
    df = pd.DataFrame({
        "player": _keys(wf["user_steamid"], wf["user_name"]),
        "name": wf["user_name"],
        "team": wf["user_team_num"].fillna(0).astype(int),
    })
    players = (df.groupby("player").agg(name=("name", "last"), team=("team", "last"), shots=("name", "size"))
               .reset_index().sort_values("shots", ascending=False))
    return parser.parse_header().get("map_name", "?"), players
