"""Testes do fantasma do counter-strafe (ghost.py) e de como ele entra nos erros (playback.add_ghosts)."""

import numpy as np
import pandas as pd
import pytest

from cs2coach.ghost import ghost_track, simulate_stop

AK_MAX, AK_OK = 215.0, 73.1        # velocidade máxima da AK e o limite de precisão (34%)


def test_parar_de_250_com_ak():
    """Conta à mão: tick 1 = 250 − 250·5,2/64 (atrito) − 5,5·215/64 (tecla oposta) = 211,2; preciso no 6º tick."""
    sim = simulate_stop(250.0, 0.0, AK_MAX, AK_OK)
    assert sim["speeds"][1] == pytest.approx(250 - 250 * 5.2 / 64 - 5.5 * 215 / 64, abs=0.01)
    assert sim["ok_tick"] == 6
    assert sim["speeds"][-1] < 1                                    # soltou a tecla no zero e parou


def test_sem_tecla_oposta_demora_mais():
    com, sem = simulate_stop(220.0, 0.0, AK_MAX, AK_OK), simulate_stop(220.0, 0.0, AK_MAX, AK_OK, counter=False)
    assert com["ok_tick"] <= 6 and sem["ok_tick"] >= 9               # medido na Dust2: ~4 × ~9,5 ticks


def test_parado_ja_esta_preciso():
    sim = simulate_stop(0.0, 0.0, AK_MAX, AK_OK)
    assert sim["ok_tick"] == 0 and np.allclose(sim["path"], 0)


def test_freia_no_sentido_contrario_ao_movimento_e_nao_volta():
    """Andando na diagonal: a tecla oposta freia contra o movimento; a posição só avança e para (não volta)."""
    sim = simulate_stop(150.0, -150.0, AK_MAX, AK_OK)
    path = sim["path"]
    assert np.all(np.diff(path[:, 0]) >= -1e-9) and np.all(np.diff(path[:, 1]) <= 1e-9)
    direcao = path[-1] / np.linalg.norm(path[-1])
    assert direcao == pytest.approx([np.sqrt(0.5), -np.sqrt(0.5)], abs=1e-6)
    assert sim["speeds"][-1] < 1


def test_caminho_do_fantasma():
    g = ghost_track((100.0, 103.5), (50.0, 50.0), 12.0, 224.0, AK_MAX, AK_OK, t0=1000, shot_tick=1020)
    assert g["t0"] == 1000 and g["x"][0] == 103.5 and g["y"][0] == 50.0 and g["z"] == 12.0
    assert len(g["x"]) == len(g["y"]) == len(g["v"]) == 1020 - 1000 + 16 + 1     # até 16 ticks depois do clique
    assert g["v"][0] == 224 and 1000 < g["ok"] < 1010
    assert g["x"][-1] == g["x"][-2] and g["x"][-1] > 103.5                      # andou para +X e ficou parado


def test_fantasma_nos_erros():
    """Começa quando viu o adversário (duelo); sem duelo, na parada medida; senão, 250 ms antes do clique."""
    from cs2coach.playback import add_ghosts
    tk = pd.DataFrame({"tick": np.arange(900, 1101), "player": "p", "X": np.arange(900, 1101) * 3.5,
                       "Y": 0.0, "Z": 0.0, "speed": 224.0})
    first = pd.DataFrame({"tick": [1000, 1050, 1090], "player": ["p", "p", "p"],
                          "stop_ticks": [np.nan, 8.0, np.nan], "wait_ticks": [np.nan, 2.0, np.nan]})
    mistakes = [{"t": 1000, "p": 0, "cat": "EM_MOVIMENTO", "max": AK_MAX, "acc": 73, "duel": 0},
                {"t": 1050, "p": 0, "cat": "PAROU_DEVAGAR", "max": AK_MAX, "acc": 73, "duel": None},
                {"t": 1090, "p": 0, "cat": "ATIROU_CEDO", "max": AK_MAX, "acc": 73, "duel": None}]
    duels = [{"a": 0, "b": 1, "a_saw": 970, "b_saw": 965, "a_shot": 1000, "b_shot": 990}]
    add_ghosts(mistakes, first, tk, duels)
    g0, g1, g2 = (m["ghost"] for m in mistakes)
    assert (g0["t0"], g0["from"], g0["opp_shot"]) == (970, "viu", 990)
    assert (g1["t0"], g1["from"], g1["opp_shot"]) == (1040, "parada", None)
    assert (g2["t0"], g2["from"]) == (1074, "antes")
    m = {"t": 1000, "p": 0, "cat": "PARADO", "max": AK_MAX, "acc": 73}
    add_ghosts([m], first.iloc[:1], tk, None)
    assert "ghost" not in m                                            # tiro bom não tem fantasma
