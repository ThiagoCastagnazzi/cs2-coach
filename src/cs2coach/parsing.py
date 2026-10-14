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

from .weapons import is_gun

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
            keys (uint16, bits na ordem de KEY_NAMES; só existe se a demo tiver `buttons`)
    rounds: um round por linha: round, start (fim do freeze), end, winner (2=T, 3=CT)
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
        ["weapon_fire", "player_hurt", "player_death", "round_start", "round_freeze_end", "round_end"],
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
    try:
        tk = parser.parse_ticks(props + ["buttons"])
    except Exception:  # demo antiga/sem a prop: segue sem as teclas
        tk = parser.parse_ticks(props)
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
        **({"keys": buttons_to_keys(tk["buttons"])} if "buttons" in tk and tk["buttons"].notna().any() else {}),
    }).sort_values(["player", "tick"]).reset_index(drop=True)
    speeds = ticks[["tick", "player", "speed"]]

    rounds = _rounds(events)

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
        meta={"file": path.name, "server": header.get("server_name", "")},
        ticks=ticks,
        rounds=rounds,
    )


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
