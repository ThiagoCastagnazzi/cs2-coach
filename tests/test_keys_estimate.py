"""Teclas estimadas pelo movimento (CS-27), com dados sintéticos."""

import numpy as np
import pandas as pd

from cs2coach.keys_estimate import BIT, FRICTION, STOP_SPEED, TICK_RATE, estimate_keys, friction_only
from cs2coach.parsing import KEY_NAMES, _ticks_keys


def _frame(vel, yaw=0.0, player="p", t0=100, **extra):
    """Uma linha por tick com a velocidade (vx, vy) dada; yaw em graus (0 = olhando para +X)."""
    vel = np.asarray(vel, dtype=float)
    n = len(vel)
    d = {"player": [player] * n, "tick": np.arange(t0, t0 + n), "vx": vel[:, 0], "vy": vel[:, 1],
         "yaw": [yaw] * n, "alive": [True] * n, "airborne": [False] * n}
    d.update({k: v for k, v in extra.items()})
    return pd.DataFrame(d)


def _brake(v, extra=0.0):
    """Próxima velocidade (1D) só com atrito, menos `extra` u/s (a tecla oposta freando junto)."""
    drop = max(abs(v), STOP_SPEED) * FRICTION / TICK_RATE + extra
    return np.sign(v) * max(0.0, abs(v) - drop)


def test_bits_batem_com_key_names():
    for name, b in BIT.items():
        assert b == 1 << KEY_NAMES.index(name)


def test_correndo_para_frente_e_W_soltar_nao_e_tecla():
    run = [[250.0, 0.0]] * 6                         # velocidade máxima constante: a aceleração repõe o atrito
    v, coast = 250.0, []
    for _ in range(6):                               # soltou tudo: só atrito
        v = _brake(v); coast.append([v, 0.0])
    k = estimate_keys(_frame(run + coast))
    assert all(k[1:6] & BIT["W"]) and not any(k[1:6] & (BIT["A"] | BIT["S"] | BIT["D"]))
    assert not any(k[7:] & (BIT["W"] | BIT["A"] | BIT["S"] | BIT["D"]))
    assert k[0] == 0                                 # 1º tick: sem o anterior não dá para estimar


def test_counter_strafe_aparece_como_tecla_oposta():
    # olhando para +X; andando para a esquerda (+Y) com A, depois frear com D (bem mais rápido que o atrito)
    vel = [[0.0, 250.0]] * 4
    v = 250.0
    for _ in range(4):
        v = _brake(v, extra=21.0); vel.append([0.0, v])
    k = estimate_keys(_frame(vel))
    assert all(k[1:4] & BIT["A"])
    assert all(k[4:8] & BIT["D"]) and not any(k[4:8] & BIT["A"])


def test_mira_girada_muda_a_tecla():
    # mesma corrida para +X, mas olhando para +Y (yaw 90°): o movimento é para a direita → D
    k = estimate_keys(_frame([[250.0, 0.0]] * 4, yaw=90.0))
    assert all(k[1:] & BIT["D"]) and not any(k[1:] & BIT["W"])


def test_no_ar_nao_estima_wasd():
    df = _frame([[250.0, 0.0]] * 4)
    df["airborne"] = [False, True, True, False]
    k = estimate_keys(df)
    assert not any(k[1:4] & BIT["W"])                # no ar e no tick em que pousou (o anterior estava no ar)


def test_ctrl_pulo_shift_e_tiro():
    n = 30
    df = _frame([[112.0, 0.0]] * n,                  # andando de Shift com AK (52% de 215)
                duck_wish=[False] * 10 + [True] * 5 + [False] * 15,
                jump_press=[500] * 20 + [507] * 10, weapon=["AK-47"] * n)
    fire = pd.DataFrame({"player": ["p", "p", "p"], "tick": [105, 111, 125]})
    k = estimate_keys(df, fire, {"AK-47": 215.0})
    t = df["tick"].to_numpy()
    assert set(t[(k & BIT["DUCK"]) > 0]) == set(range(110, 115))
    assert set(t[(k & BIT["JUMP"]) > 0]) == {120}                   # só no tick em que o valor mudou
    assert set(t[(k & BIT["FIRE"]) > 0]) == set(range(105, 112)) | {125}   # 105→111 = rajada (M1 segurado)
    walk = (k & BIT["WALK"]) > 0
    assert walk[1:10].all() and not walk[10:15].any()               # agachado não é Shift


def test_pulo_pela_velocidade_vertical_quando_nao_ha_a_prop():
    df = _frame([[0.0, 0.0]] * 6, vz=[0.0, 0.0, 280.0, 270.0, 250.0, 0.0])
    k = estimate_keys(df)
    assert list(df["tick"][(k & BIT["JUMP"]) > 0]) == [102]


def test_ordem_das_linhas_e_jogadores_misturados():
    a = _frame([[250.0, 0.0]] * 5, player="a")
    b = _frame([[0.0, 250.0]] * 5, player="b")
    df = pd.concat([a, b]).sample(frac=1.0, random_state=3).reset_index(drop=True)
    k = estimate_keys(df)
    for i, r in df.iterrows():
        if r["tick"] == 100:
            assert k[i] == 0
        elif r["player"] == "a":
            assert k[i] & BIT["W"]
        else:
            assert k[i] & BIT["A"]


def test_friction_only_igual_ao_cs2():
    vx, vy = friction_only(np.array([250.0, 50.0, 0.0]), np.array([0.0, 0.0, 0.0]))
    assert np.allclose(vx, [250 - 250 * 5.2 / 64, 50 - 80 * 5.2 / 64, 0.0])   # abaixo de 80 u/s o atrito usa 80


def _tk(**cols):
    n = 3
    base = {"steamid": [7656] * n, "name": ["x"] * n, "tick": [1, 2, 3], "velocity_X": [250.0] * n,
            "velocity_Y": [0.0] * n, "yaw": [0.0] * n, "is_alive": [True] * n, "active_weapon_name": ["AK-47"] * n}
    base.update(cols)
    return pd.DataFrame(base)


def test_parsing_usa_buttons_quando_existe_e_estima_quando_nao():
    keys, src = _ticks_keys(_tk(buttons=[8.0, 8.0, 8.0]), None)      # 1<<3 = W no bitfield do demoparser
    assert src == "demo" and list(keys) == [BIT["W"]] * 3
    keys, src = _ticks_keys(_tk(), None)
    assert src == "estimado" and keys[1] & BIT["W"] and keys[2] & BIT["W"]
    keys, src = _ticks_keys(_tk(buttons=[np.nan] * 3), None)         # coluna vazia = não grava
    assert src == "estimado"
