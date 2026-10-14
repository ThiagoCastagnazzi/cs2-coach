"""Fantasma do tiro certo (CS-46): e se você tivesse feito o counter-strafe?

Simula, tick a tick (64/s), o jogador parando com a tecla oposta a partir de um momento (o tick em que viu o
adversário) e diz quando o tiro ficaria preciso. A física é a do movimento no chão do Source/CS2, a mesma do
`keys_estimate.py` (CS-27) para o atrito:

- **atrito** primeiro: a velocidade perde `max(v, sv_stopspeed) · sv_friction / 64` (80 e 5,2);
- **tecla oposta** depois: acelera até `sv_accelerate · v_máx / 64` por tick (5,5 × a velocidade máxima da arma) na
  direção contrária ao movimento, sem passar de `v_máx` no sentido oposto;
- a tecla é **solta quando a velocidade cruza zero** na direção original (é isso que é o counter-strafe);
- a posição anda com a velocidade nova de cada tick.

Funções puras (sem I/O); posições/velocidades em unidades do CS.
"""
from __future__ import annotations

import numpy as np

TICK_RATE = 64
FRICTION = 5.2          # sv_friction
STOP_SPEED = 80.0       # sv_stopspeed
ACCELERATE = 5.5        # sv_accelerate
MAX_TICKS = 64          # 1 s: nenhuma parada leva tanto


def simulate_stop(vx: float, vy: float, max_speed: float, accurate_speed: float,
                  counter: bool = True, max_ticks: int = MAX_TICKS) -> dict:
    """Parada a partir da velocidade (vx, vy). Devolve `speeds` e `path` (deslocamento x, y acumulado) a cada tick
    (o índice 0 é o ponto de partida) e `ok_tick` = primeiro tick com a velocidade ≤ `accurate_speed` (0 = já
    estava preciso; None = não chegou em `max_ticks`). `counter=False` = só soltar a tecla (atrito)."""
    v = np.array([vx, vy], dtype=float)
    sp0 = float(np.hypot(*v))
    d0 = v / sp0 if sp0 > 0 else np.zeros(2)
    pos = np.zeros(2)
    speeds, path = [sp0], [pos.copy()]
    ok = 0 if sp0 <= accurate_speed else None
    pressing = counter and sp0 > 0
    for t in range(1, max_ticks + 1):
        sp = float(np.hypot(*v))
        if sp > 0:                                          # atrito
            v *= max(0.0, sp - max(sp, STOP_SPEED) * FRICTION / TICK_RATE) / sp
        if pressing:                                        # tecla oposta, até a velocidade cruzar zero
            along = float(v @ d0)
            add = max_speed + along                         # quanto falta para v_máx no sentido −d0
            v -= d0 * min(ACCELERATE * max_speed / TICK_RATE, max(0.0, add))
            if float(v @ d0) <= 0:
                v -= d0 * float(v @ d0)                     # soltou no zero: sobra só o que era de lado
                pressing = False
        pos = pos + v / TICK_RATE
        speeds.append(float(np.hypot(*v)))
        path.append(pos.copy())
        if ok is None and speeds[-1] <= accurate_speed:
            ok = t
        if ok is not None and not pressing and speeds[-1] < 1:
            break
    return {"speeds": speeds, "path": np.array(path), "ok_tick": ok}


def ghost_track(x: tuple[float, float], y: tuple[float, float], z: float, speed: float, max_speed: float,
                accurate_speed: float, t0: int, shot_tick: int, hold: int = 16) -> dict:
    """Fantasma para o visualizador: parte do tick `t0` com a posição/velocidade reais (`x`/`y` = posição no tick
    anterior e em `t0`; o módulo da velocidade vem de `speed`, a direção do deslocamento) e para com counter-strafe.
    O caminho segue até `hold` ticks depois do clique (parado no fim). `ok` = tick absoluto em que ficaria preciso."""
    dx, dy = (x[1] - x[0]), (y[1] - y[0])
    n = float(np.hypot(dx, dy))
    vx, vy = (dx / n * speed, dy / n * speed) if n > 0 else (0.0, 0.0)
    sim = simulate_stop(vx, vy, max_speed, accurate_speed)
    span = max(len(sim["path"]), shot_tick - t0 + hold + 1)
    path = np.vstack([sim["path"], np.repeat(sim["path"][-1:], span - len(sim["path"]), axis=0)])
    v = sim["speeds"] + [sim["speeds"][-1]] * (span - len(sim["speeds"]))
    return {"t0": int(t0), "x": np.round(x[1] + path[:, 0], 1).tolist(), "y": np.round(y[1] + path[:, 1], 1).tolist(),
            "z": round(float(z), 1), "v": [round(s) for s in v],
            "ok": None if sim["ok_tick"] is None else int(t0 + sim["ok_tick"])}
