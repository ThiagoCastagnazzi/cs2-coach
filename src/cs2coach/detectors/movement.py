"""Detector de movimento no tiro / counter-strafe.

Para cada tiro, olha a velocidade do jogador nos ticks anteriores e
classifica como ele estava se movendo quando atirou.

Categorias (coluna `category`):
    PARADO          já estava parado; nada a corrigir
    COUNTER_STRAFE  vinha correndo e parou rápido (≤ N ticks) antes de atirar
    PAROU_DEVAGAR   vinha correndo e parou só soltando a tecla (> N ticks)
    ATIROU_CEDO     estava parando, mas atirou antes de ficar preciso
    EM_MOVIMENTO    atirou andando/correndo, sem tentar parar
    NO_AR           atirou pulando/caindo
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import AnalysisConfig
from ..weapons import max_speed

PARADO = "PARADO"
COUNTER_STRAFE = "COUNTER_STRAFE"
PAROU_DEVAGAR = "PAROU_DEVAGAR"
ATIROU_CEDO = "ATIROU_CEDO"
EM_MOVIMENTO = "EM_MOVIMENTO"
NO_AR = "NO_AR"

CATEGORIES = [PARADO, COUNTER_STRAFE, PAROU_DEVAGAR, ATIROU_CEDO, EM_MOVIMENTO, NO_AR]
GOOD = {PARADO, COUNTER_STRAFE}
ERRORS = {PAROU_DEVAGAR, ATIROU_CEDO, EM_MOVIMENTO, NO_AR}
INACCURATE = {ATIROU_CEDO, EM_MOVIMENTO, NO_AR}  # tiro saiu impreciso

LABELS = {
    PARADO: "Parado",
    COUNTER_STRAFE: "Counter-strafe",
    PAROU_DEVAGAR: "Parou devagar (soltou a tecla)",
    ATIROU_CEDO: "Atirou antes de parar",
    EM_MOVIMENTO: "Atirou em movimento",
    NO_AR: "Atirou no ar",
}


def mark_bursts(shots: pd.DataFrame, cfg: AnalysisConfig) -> pd.DataFrame:
    """Agrupa tiros em rajadas e marca o primeiro tiro de cada uma."""
    shots = shots.sort_values(["player", "tick"]).copy()
    gap = shots.groupby("player")["tick"].diff()
    weapon_changed = shots["weapon"] != shots.groupby("player")["weapon"].shift()
    new_burst = gap.isna() | (gap > cfg.burst_gap_ticks) | weapon_changed
    shots["burst_id"] = new_burst.cumsum()
    shots["first_shot"] = new_burst.values
    shots["bullet_in_burst"] = shots.groupby("burst_id").cumcount() + 1
    return shots


def _speed_index(speeds: pd.DataFrame) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    out = {}
    for player, g in speeds.groupby("player", sort=False):
        g = g.sort_values("tick")
        out[player] = (g["tick"].to_numpy(), g["speed"].to_numpy())
    return out


def classify_one(
    shot_tick: int,
    shot_speed: float,
    airborne: bool,
    vmax: float,
    ticks: np.ndarray | None,
    speeds: np.ndarray | None,
    cfg: AnalysisConfig,
) -> tuple[str, float, float]:
    """Classifica um tiro. Retorna (categoria, ticks_de_parada, ticks_de_espera).

    ticks_de_parada: do último tick "correndo" até o primeiro tick "preciso".
    ticks_de_espera: do primeiro tick "preciso" até o tiro.
    (NaN quando não se aplica.)
    """
    thr = cfg.accurate_speed_ratio * vmax
    fast = cfg.fast_speed_ratio * vmax

    if airborne:
        return NO_AR, np.nan, np.nan

    # Janela de velocidades antes do tiro
    if ticks is not None and len(ticks):
        lo = np.searchsorted(ticks, shot_tick - cfg.lookback_ticks, side="left")
        hi = np.searchsorted(ticks, shot_tick, side="right")
        wt, ws = ticks[lo:hi], speeds[lo:hi]
    else:
        wt, ws = np.array([]), np.array([])

    fast_idx = np.flatnonzero(ws >= fast)
    was_running = len(fast_idx) > 0

    if shot_speed > thr:
        if was_running and shot_speed < fast and fast_idx[-1] < len(ws) - 1:
            return ATIROU_CEDO, np.nan, np.nan
        return EM_MOVIMENTO, np.nan, np.nan

    if not was_running:
        return PARADO, np.nan, np.nan

    last_fast = fast_idx[-1]
    after = np.flatnonzero(ws[last_fast:] <= thr)
    if len(after) == 0:  # não deveria acontecer (tiro está abaixo do limiar)
        return COUNTER_STRAFE, np.nan, np.nan
    acc_idx = last_fast + after[0]
    decel = float(wt[acc_idx] - wt[last_fast])
    wait = float(shot_tick - wt[acc_idx])
    cat = COUNTER_STRAFE if decel <= cfg.counter_strafe_max_ticks else PAROU_DEVAGAR
    return cat, decel, wait


def classify_shots(shots: pd.DataFrame, speeds: pd.DataFrame, cfg: AnalysisConfig) -> pd.DataFrame:
    """Adiciona as colunas: burst_id, first_shot, bullet_in_burst, max_speed,
    accurate_speed, speed_ratio, category, stop_ticks, wait_ticks."""
    shots = mark_bursts(shots, cfg)
    index = _speed_index(speeds)

    vmax = np.array([max_speed(w, s) for w, s in zip(shots["weapon"], shots["scoped"])])
    shots["max_speed"] = vmax
    shots["accurate_speed"] = vmax * cfg.accurate_speed_ratio
    shots["speed_ratio"] = shots["speed"] / vmax

    cats, stops, waits = [], [], []
    for row, vm in zip(shots.itertuples(index=False), vmax):
        ticks, sp = index.get(row.player, (None, None))
        c, d, w = classify_one(row.tick, row.speed, row.airborne, vm, ticks, sp, cfg)
        cats.append(c)
        stops.append(d)
        waits.append(w)

    shots["category"] = cats
    shots["stop_ticks"] = stops
    shots["wait_ticks"] = waits
    return shots
