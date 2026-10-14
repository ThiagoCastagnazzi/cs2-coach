"""Detector de acerto: liga cada tiro ao dano que ele causou.

No CS2 o evento `player_hurt` sai no MESMO tick do `weapon_fire` que o
causou, então ligamos por (atirador, tick). Também marcamos se o jogador
morreu logo depois do tiro — um erro mecânico que custou a vida pesa mais.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DEATH_WINDOW_TICKS = 128  # 2 s


def link_hits(shots: pd.DataFrame, hurts: pd.DataFrame) -> pd.DataFrame:
    """Adiciona: hit (bool), headshot_hit (bool), damage (int)."""
    shots = shots.copy()
    if hurts.empty:
        shots["hit"] = False
        shots["headshot_hit"] = False
        shots["damage"] = 0
        return shots

    agg = (
        hurts.assign(is_head=hurts["hitgroup"].astype(str).str.lower().eq("head"))
        .groupby(["attacker", "tick"])
        .agg(damage=("dmg_health", "sum"), headshot_hit=("is_head", "any"))
        .reset_index()
        .rename(columns={"attacker": "player"})
    )
    # Se o jogador deu 2+ tiros no mesmo tick (raro), o dano vai para o primeiro.
    first_in_tick = ~shots.duplicated(["player", "tick"])
    merged = shots.merge(agg, on=["player", "tick"], how="left")
    dup = ~first_in_tick.to_numpy()
    damage = merged["damage"].astype(float).to_numpy().copy()
    head = merged["headshot_hit"].astype(object).to_numpy().copy()
    damage[dup] = np.nan
    head[dup] = None
    merged["damage"] = np.nan_to_num(damage, nan=0).astype(int)
    merged["headshot_hit"] = pd.Series(head, index=merged.index).fillna(False).astype(bool)
    merged["hit"] = merged["damage"] > 0
    return merged


def mark_deaths_after(shots: pd.DataFrame, deaths: pd.DataFrame,
                      window: int = DEATH_WINDOW_TICKS) -> pd.DataFrame:
    """Adiciona `died_after`: o atirador morreu até `window` ticks depois do tiro."""
    shots = shots.copy()
    died = np.zeros(len(shots), dtype=bool)
    if not deaths.empty:
        by_player = {p: np.sort(g["tick"].to_numpy()) for p, g in deaths.groupby("victim")}
        for i, (p, t) in enumerate(zip(shots["player"], shots["tick"])):
            dt = by_player.get(p)
            if dt is None:
                continue
            j = np.searchsorted(dt, t, side="left")
            died[i] = j < len(dt) and dt[j] - t <= window
    shots["died_after"] = died
    return shots
