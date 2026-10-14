"""Teclas estimadas quando a demo não grava `buttons` (CS-27; demos da FACEIT).

Função pura sobre DataFrames: recebe o estado tick a tick e devolve as teclas no mesmo formato de
`parsing.buttons_to_keys` (uint16, bits na ordem de `parsing.KEY_NAMES`). Não lê a demo.

Como funciona (física do movimento no chão do CS2, 64 ticks/s):
- Atrito: a cada tick a velocidade horizontal perde `max(v, 80) · 5,2 / 64` (sv_stopspeed 80, sv_friction 5,2).
- Aceleração: com W/A/S/D apertado o jogador ganha até `5,5 · v_máx / 64` (~20 u/s por tick) na direção das
  teclas — inclusive na velocidade máxima, onde ela só repõe o que o atrito tirou.
- Então: resíduo = velocidade agora − (velocidade do tick anterior só com atrito). Projetado na frente/lado da
  mira (`yaw`), o sinal diz a tecla: frente > +5 → W, < −5 → S; esquerda > +5 → A, < −5 → D. Frear mais rápido
  que o atrito = tecla oposta, ou seja, o counter-strafe aparece sozinho.
- Calibrado na Mirage de teste (que tem `buttons`): ver `KEY_THRESHOLD` e CLAUDE.md.

Outras teclas:
- Ctrl: `m_bDesiresDuck` (bate 100% com o DUCK de `buttons` na Mirage); sem a prop, `duck > 0,5`.
- Espaço: troca de `m_nLastActualJumpPressTick` (valor numa base de tempo própria; só a mudança importa);
  sem a prop, velocidade vertical subindo de repente para > 200 u/s (pulo de verdade, inclusive pela roda do mouse).
- Shift (andar): no chão, sem agachar, velocidade estável entre 42% e 58% da máxima da arma (andar = 52%).
- M1: os ticks de `weapon_fire` do jogador, e o intervalo entre tiros de uma mesma rajada (spray = M1 segurado).
No ar só Espaço/Ctrl/M1 são estimados (a aceleração no ar é pequena demais para separar as teclas).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TICK_RATE = 64
FRICTION = 5.2           # sv_friction
STOP_SPEED = 80.0        # sv_stopspeed
# u/s por tick. Mirage (404 mil ticks no chão): 3 → 95,26%, 5 → 95,24%, 7 → 94,15%, 9 → 92,46% de acerto médio
# em W/A/S/D. 5 tem a melhor precisão com quase o mesmo acerto (menos tecla "fantasma" acesa).
KEY_THRESHOLD = 5.0
WALK_MIN, WALK_MAX = 0.42, 0.58   # fração da velocidade máxima da arma
WALK_STABLE = 3.0                 # u/s: variação máxima entre ticks para contar como "andando de Shift"
JUMP_VZ = 200.0
FIRE_HOLD = 12               # ticks: tiros mais próximos que isso = M1 segurado (spray de AK: 1 tiro a cada ~6 ticks)

# bits na ordem de parsing.KEY_NAMES (W, A, S, D, JUMP, DUCK, WALK, FIRE, M2, RELOAD, USE)
BIT = {"W": 1 << 0, "A": 1 << 1, "S": 1 << 2, "D": 1 << 3, "JUMP": 1 << 4, "DUCK": 1 << 5, "WALK": 1 << 6, "FIRE": 1 << 7}


def friction_only(vx: np.ndarray, vy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Velocidade do próximo tick se nenhuma tecla estivesse apertada (só o atrito do chão)."""
    sp = np.hypot(vx, vy)
    drop = np.maximum(sp, STOP_SPEED) * FRICTION / TICK_RATE
    k = np.where(sp > 0, np.maximum(0.0, sp - drop) / np.where(sp > 0, sp, 1.0), 0.0)
    return vx * k, vy * k


def estimate_keys(df: pd.DataFrame, fire: pd.DataFrame | None = None, weapon_max: dict | None = None) -> np.ndarray:
    """Teclas estimadas por linha de `df` (mesma ordem).

    `df`: player, tick, vx, vy, yaw (graus), alive e, se houver: vz, airborne, duck (0..1), duck_wish (bool),
    jump_press (valor de m_nLastActualJumpPressTick), weapon (nome da arma na mão).
    `fire`: player, tick dos `weapon_fire`. `weapon_max`: nome da arma → velocidade máxima (u/s).
    """
    n = len(df)
    out = np.zeros(n, dtype=np.uint16)
    if n == 0:
        return out
    order = np.lexsort((df["tick"].to_numpy(), df["player"].astype(str).to_numpy()))
    d = df.iloc[order].reset_index(drop=True)
    player = d["player"].astype(str).to_numpy()
    tick = d["tick"].to_numpy().astype(np.int64)
    same = np.r_[False, (player[1:] == player[:-1]) & (tick[1:] == tick[:-1] + 1)]   # tick anterior do mesmo jogador

    def prev(a, fill=np.nan):
        p = np.r_[fill, a[:-1]].astype(np.float64)
        return np.where(same, p, fill)

    vx = d["vx"].to_numpy(np.float64); vy = d["vy"].to_numpy(np.float64)
    alive = d["alive"].to_numpy().astype(bool)
    air = d["airborne"].fillna(False).to_numpy().astype(bool) if "airborne" in d else np.zeros(n, bool)
    pair = prev(air.astype(np.float64), 1.0) > 0.5
    ground = alive & ~air & ~pair & same

    # W/A/S/D: resíduo da aceleração no referencial da mira
    fx, fy = friction_only(np.nan_to_num(prev(vx)), np.nan_to_num(prev(vy)))
    ax, ay = vx - fx, vy - fy
    yaw = np.radians(d["yaw"].to_numpy(np.float64))
    fwd = ax * np.cos(yaw) + ay * np.sin(yaw)
    left = -ax * np.sin(yaw) + ay * np.cos(yaw)
    keys = np.zeros(n, dtype=np.uint16)
    th = KEY_THRESHOLD
    for name, cond in (("W", fwd > th), ("S", fwd < -th), ("A", left > th), ("D", left < -th)):
        keys |= np.where(ground & np.nan_to_num(cond, nan=False).astype(bool), BIT[name], 0).astype(np.uint16)

    # Ctrl
    if "duck_wish" in d:
        duck = d["duck_wish"].fillna(False).to_numpy().astype(bool)
    else:
        duck = d["duck"].fillna(0).to_numpy() > 0.5 if "duck" in d else np.zeros(n, bool)
    keys |= np.where(alive & duck, BIT["DUCK"], 0).astype(np.uint16)

    # Espaço
    jump = np.zeros(n, bool)
    if "jump_press" in d and d["jump_press"].notna().any():
        jp = d["jump_press"].to_numpy(np.float64)
        pj = prev(jp)
        jump = same & np.isfinite(jp) & np.isfinite(pj) & (jp != pj)
    elif "vz" in d:
        vz = d["vz"].to_numpy(np.float64)
        jump = (vz > JUMP_VZ) & ~(prev(vz, 0.0) > JUMP_VZ)
    keys |= np.where(alive & jump, BIT["JUMP"], 0).astype(np.uint16)

    # Shift: velocidade estável perto de 52% da máxima da arma
    if weapon_max and "weapon" in d:
        vmax = d["weapon"].astype(str).map(weapon_max).astype(float).fillna(250.0).to_numpy()
        sp = np.hypot(vx, vy)
        stable = np.abs(sp - np.hypot(np.nan_to_num(prev(vx)), np.nan_to_num(prev(vy)))) < WALK_STABLE
        walk = ground & ~duck & stable & (sp > WALK_MIN * vmax) & (sp < WALK_MAX * vmax)
        keys |= np.where(walk, BIT["WALK"], 0).astype(np.uint16)

    # M1: ticks dos tiros; numa rajada (tiros do mesmo jogador a ≤ FIRE_HOLD ticks) o botão fica apertado entre eles
    if fire is not None and len(fire):
        fk = set()
        f = fire.assign(player=fire["player"].astype(str), tick=fire["tick"].astype(np.int64)).sort_values(["player", "tick"])
        for p, g in f.groupby("player"):
            ts = g["tick"].to_numpy()
            for t0, t1 in zip(ts, np.r_[ts[1:], ts[-1]]):
                end = t1 if 0 < t1 - t0 <= FIRE_HOLD else t0
                fk.update((p, t) for t in range(int(t0), int(end) + 1))
        hit = np.fromiter(((p, t) in fk for p, t in zip(player, tick)), bool, n)
        keys |= np.where(hit, BIT["FIRE"], 0).astype(np.uint16)

    out[order] = keys
    return out
