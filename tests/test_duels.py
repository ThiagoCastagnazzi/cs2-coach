"""Testes da tabela de duelos (detectors/duels.py) com uma parede sintética e dois jogadores."""

import numpy as np
import pandas as pd
import pytest

from cs2coach.config import AnalysisConfig
from cs2coach.detectors.duels import COLUMNS, build_duels, duel_stats
from cs2coach.visibility import Visibility

# parede no plano x = 0, de y = −100 a 100 e z = −100 a 300: esconde quem está atrás dela
PAREDE = Visibility(np.array([[[0, -100, -100], [0, 100, -100], [0, 100, 300]],
                              [[0, -100, -100], [0, 100, 300], [0, -100, 300]]], np.float32))
A, B = "1_a", "2_b"                      # chaves dos jogadores (a < b)


def _ticks(t0, t1, y_b, yaw_b=180.0, b_vivo=lambda t: True):
    """A (TR) parado em (−500, 0) olhando para +X; B (CT) em (500, y_b(t)) olhando para −X (+ desvio)."""
    rows = []
    for t in range(t0, t1 + 1):
        rows.append((t, A, -500.0, 0.0, 0.0, 0.0, 0.0, True, 2, 0.0))
        rows.append((t, B, 500.0, y_b(t), 0.0, 0.0, yaw_b, b_vivo(t), 3, 0.0))
    return pd.DataFrame(rows, columns=["tick", "player", "X", "Y", "Z", "pitch", "yaw", "alive", "team", "duck"])


def _vazio(cols):
    return pd.DataFrame(columns=cols)


SHOTS0 = _vazio(["tick", "player"])
DEATHS0 = _vazio(["tick", "victim", "attacker", "weapon", "headshot"])
ROUNDS = pd.DataFrame({"round": [1], "start": [100], "end": [400], "winner": [2]})


def test_duelo_comeca_quando_aparece_e_termina_na_morte():
    tk = _ticks(100, 400, lambda t: 300.0 if t >= 121 else 0.0, yaw_b=250.0, b_vivo=lambda t: t < 150)
    shots = pd.DataFrame({"tick": [130, 133], "player": [A, A]})
    deaths = pd.DataFrame({"tick": [150], "victim": [B], "attacker": [A], "weapon": ["ak47"], "headshot": [True]})
    d = build_duels(tk, shots, deaths, ROUNDS, PAREDE)
    assert list(d.columns) == COLUMNS and len(d) == 1
    r = d.iloc[0]
    assert r["start"] == 122                     # aparece no 121; o refinamento é de 2 em 2 ticks
    assert (r["a"], r["b"], r["winner"], r["end"]) == (A, B, A, 150)
    assert r["first_seen_by"] == A               # A já mirava em B (17°); B olhava 70° para o lado (53° de B)
    assert r["a_angle"] < 45 < r["b_angle"]
    assert r["a_first_shot_tick"] == 130 and np.isnan(r["b_first_shot_tick"])
    assert r["distance"] == pytest.approx(np.hypot(1000, 300), abs=1)


def test_smoke_no_caminho_nao_vira_duelo():
    tk = _ticks(100, 400, lambda t: 300.0 if t >= 121 else 0.0)
    smoke = pd.DataFrame({"start": [100], "end": [400], "X": [0.0], "Y": [160.0], "Z": [0.0]})
    assert build_duels(tk, SHOTS0, DEATHS0, ROUNDS, PAREDE).shape[0] == 1
    assert build_duels(tk, SHOTS0, DEATHS0, ROUNDS, PAREDE, smoke).empty


@pytest.mark.parametrize("escondido,duelos", [(40, 1), (120, 2)])
def test_buraco_curto_nao_separa_o_duelo(escondido, duelos):
    """Some atrás da parede por `escondido` ticks: menos de 1 s (jiggle) continua o mesmo duelo."""
    volta = 200 + escondido
    tk = _ticks(100, 400, lambda t: 300.0 if (121 <= t < 200 or t >= volta) else 0.0)
    assert len(build_duels(tk, SHOTS0, DEATHS0, ROUNDS, PAREDE)) == duelos


def test_fim_do_round_e_pos_round():
    """Visão até o fim dos ticks: o duelo vai até `duel_post_round_ticks` depois do round_end, não além."""
    cfg = AnalysisConfig(duel_post_round_ticks=50)
    tk = _ticks(100, 700, lambda t: 300.0 if t >= 121 else 0.0)
    d = build_duels(tk, SHOTS0, DEATHS0, ROUNDS, PAREDE, cfg=cfg)
    assert len(d) == 1 and d.iloc[0]["end"] <= 450 and d.iloc[0]["round"] == 1


def test_morto_por_outro_nao_tem_vencedor():
    tk = _ticks(100, 400, lambda t: 300.0 if t >= 121 else 0.0, b_vivo=lambda t: t < 150)
    deaths = pd.DataFrame({"tick": [150], "victim": [B], "attacker": ["3_outro"], "weapon": ["hegrenade"],
                           "headshot": [False]})
    r = build_duels(tk, SHOTS0, deaths, ROUNDS, PAREDE).iloc[0]
    assert r["winner"] == "" and r["end"] == 150


def test_estatisticas():
    d = pd.DataFrame({"a": [A, A, A, A], "b": [B, B, B, B], "first_seen_by": [A, A, B, ""],
                      "winner": [A, B, B, ""]})
    s = duel_stats(d, A)
    assert (s["duels"], s["won"], s["lost"], s["win_pct"]) == (4, 1, 2, 33.3)
    assert s["seen_first_pct"] == 50.0 and s["win_pct_seen_first"] == 50.0
    assert duel_stats(d) == {"duels": 4, "decided": 3, "win_pct_seen_first": 66.7}


def test_quem_viu_reacao_exposicao_e_mira():
    """CS-45: os dois numa reta; B começa de costas (olhando para +X, longe de A) e vira no tick 160."""
    tk = _ticks(100, 400, lambda t: 300.0 if t >= 121 else 0.0)
    tk.loc[(tk["player"] == B) & (tk["tick"] < 160), "yaw"] = 0.0          # de costas para A
    shots = pd.DataFrame({"tick": [176, 200], "player": [A, B]})
    r = build_duels(tk, shots, DEATHS0, ROUNDS, PAREDE).iloc[0]
    assert r["a_saw_tick"] == 121 and r["b_saw_tick"] == 160               # A já olhava; B só ao virar
    assert r["first_seen_by"] == A
    assert r["a_reaction_ms"] == pytest.approx((176 - 121) * 15.625, abs=1)
    assert r["b_reaction_ms"] == pytest.approx((200 - 160) * 15.625, abs=1)
    assert r["b_exposed_ms"] == pytest.approx((200 - 121) * 15.625, abs=1)   # A via B desde o 121
    assert r["a_exposed_ms"] == pytest.approx((176 - 160) * 15.625, abs=1)
    # mira de A (yaw 0, pitch 0) até a cabeça de B (1000 u à frente, 300 u ao lado, mesma altura)
    assert r["a_aim_yaw_deg"] == pytest.approx(np.degrees(np.arctan2(300, 1000)), abs=0.2)
    assert r["a_aim_pitch_deg"] == pytest.approx(0, abs=0.2)


def test_nunca_viu():
    """B de costas o duelo inteiro: sem b_saw_tick nem tempos de B."""
    tk = _ticks(100, 400, lambda t: 300.0 if t >= 121 else 0.0, yaw_b=0.0)
    r = build_duels(tk, pd.DataFrame({"tick": [176], "player": [A]}), DEATHS0, ROUNDS, PAREDE).iloc[0]
    assert np.isnan(r["b_saw_tick"]) and np.isnan(r["b_reaction_ms"]) and r["first_seen_by"] == A
