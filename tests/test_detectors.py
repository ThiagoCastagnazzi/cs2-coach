"""Testes dos detectores com dados sintéticos (não precisam de demo)."""

import numpy as np
import pandas as pd
import pytest

from cs2coach.analysis import analyze, player_stats
from cs2coach.config import AnalysisConfig
from cs2coach.detectors import accuracy, movement
from cs2coach.parsing import MatchData

CFG = AnalysisConfig()
AK = 215.0
THR = AK * CFG.accurate_speed_ratio  # ~73


def speed_profile(profile: list[float], end_tick: int = 1000) -> tuple[np.ndarray, np.ndarray]:
    ticks = np.arange(end_tick - len(profile) + 1, end_tick + 1)
    return ticks, np.array(profile, dtype=float)


def classify(profile, shot_speed=None, airborne=False):
    ticks, sp = speed_profile(profile)
    s = sp[-1] if shot_speed is None else shot_speed
    return movement.classify_one(int(ticks[-1]), s, airborne, AK, ticks, sp, CFG)


# --- classify_one ------------------------------------------------------------

def test_parado():
    cat, stop, wait = classify([0.0] * 30)
    assert cat == movement.PARADO and np.isnan(stop)


def test_counter_strafe_rapido():
    # último tick correndo (215) -> preciso (40) em 3 ticks; atira 4 ticks depois
    prof = [215] * 20 + [150, 90, 40, 5] + [0, 0, 0]
    cat, stop, wait = classify(prof)
    assert cat == movement.COUNTER_STRAFE
    assert stop == 3 and wait == 4


def test_parou_devagar():
    # só soltou a tecla: atrito leva ~10 ticks
    prof = [215] * 20 + [190, 170, 150, 130, 115, 100, 90, 80, 72, 60] + [0]
    cat, stop, _ = classify(prof)
    assert cat == movement.PAROU_DEVAGAR
    assert stop > CFG.counter_strafe_max_ticks


def test_atirou_cedo():
    prof = [215] * 20 + [150, 110]
    cat, *_ = classify(prof)
    assert cat == movement.ATIROU_CEDO


def test_em_movimento_correndo():
    cat, *_ = classify([215] * 30)
    assert cat == movement.EM_MOVIMENTO


def test_em_movimento_andando_devagar():
    # shift-walk constante acima do limiar, sem nunca ter corrido
    cat, *_ = classify([110] * 30)
    assert cat == movement.EM_MOVIMENTO


def test_no_ar():
    cat, *_ = classify([0] * 30, airborne=True)
    assert cat == movement.NO_AR


def test_limiar_exato_e_preciso():
    cat, *_ = classify([0] * 29 + [THR])
    assert cat == movement.PARADO


# --- rajadas ---------------------------------------------------------------

def test_mark_bursts():
    shots = pd.DataFrame({
        "player": ["a"] * 5,
        "tick": [100, 106, 112, 300, 306],
        "weapon": ["weapon_ak47"] * 5,
    })
    out = movement.mark_bursts(shots, CFG)
    assert out["first_shot"].tolist() == [True, False, False, True, False]
    assert out["bullet_in_burst"].tolist() == [1, 2, 3, 1, 2]


def test_troca_de_arma_inicia_rajada():
    shots = pd.DataFrame({"player": ["a"] * 2, "tick": [100, 105],
                          "weapon": ["weapon_ak47", "weapon_deagle"]})
    assert movement.mark_bursts(shots, CFG)["first_shot"].tolist() == [True, True]


# --- acerto ----------------------------------------------------------------

def test_link_hits_e_mortes():
    shots = pd.DataFrame({"player": ["a", "a", "b"], "tick": [10, 20, 30]})
    hurts = pd.DataFrame({"attacker": ["a", "a"], "victim": ["b", "c"], "tick": [10, 10],
                          "weapon": ["ak47"] * 2, "hitgroup": ["head", "chest"], "dmg_health": [100, 27]})
    deaths = pd.DataFrame({"victim": ["a"], "attacker": ["b"], "tick": [100],
                           "weapon": ["ak47"], "headshot": [False]})
    out = accuracy.mark_deaths_after(accuracy.link_hits(shots, hurts), deaths)
    assert out["hit"].tolist() == [True, False, False]
    assert out["damage"].tolist() == [127, 0, 0]
    assert out["headshot_hit"].tolist() == [True, False, False]
    assert out["died_after"].tolist() == [True, True, False]


# --- ponta a ponta (sem demo) ----------------------------------------------

def make_match() -> MatchData:
    """Jogador 'ruim' atira correndo; jogador 'bom' faz counter-strafe."""
    rows_shots, rows_speed, rows_hurt = [], [], []
    for i in range(12):
        t0 = 1000 + i * 200
        # bom: corre, para em 4 ticks, atira e acerta
        prof = [215] * 20 + [150, 90, 40, 5, 0, 0]
        for k, s in enumerate(prof):
            rows_speed.append(("bom", t0 - len(prof) + 1 + k, s))
        rows_shots.append(("bom", "Bom", t0, s))
        rows_hurt.append(("bom", "ruim", t0))
        # ruim: atira correndo e erra
        for k in range(26):
            rows_speed.append(("ruim", t0 - 25 + k, 215.0))
        rows_shots.append(("ruim", "Ruim", t0, 215.0))

    shots = pd.DataFrame(rows_shots, columns=["player", "name", "tick", "speed"]).assign(
        round=1, team=2, weapon="weapon_ak47", scoped=False, airborne=False, ducking=False)
    speeds = pd.DataFrame(rows_speed, columns=["player", "tick", "speed"])
    hurts = pd.DataFrame(rows_hurt, columns=["attacker", "victim", "tick"]).assign(
        weapon="ak47", hitgroup="head", dmg_health=100)
    deaths = pd.DataFrame(columns=["tick", "victim", "attacker", "weapon", "headshot"])
    players = pd.DataFrame({"player": ["bom", "ruim"], "name": ["Bom", "Ruim"], "team": [2, 2], "shots": [12, 12]})
    return MatchData("de_test", shots, hurts, deaths, speeds, players, {"file": "sintetico.dem"})


def test_analyze_ponta_a_ponta():
    rep = analyze(make_match(), CFG)
    by = {p["name"]: p for p in rep["players"]}
    bom, ruim = by["Bom"]["stats"], by["Ruim"]["stats"]

    assert bom["first_shot_dist"][movement.COUNTER_STRAFE] == 100.0
    assert bom["counter_strafe_rate"] == 100.0
    assert bom["stop_time_ms"] == pytest.approx(3 * 15.625, abs=0.1)
    assert ruim["first_shot_dist"][movement.EM_MOVIMENTO] == 100.0
    assert ruim["first_shot_accuracy"] == 0.0

    sev_ruim = {d["title"]: d["severity"] for d in by["Ruim"]["diagnostics"]}
    assert sev_ruim["Tiros em movimento"] == "critical"
    assert by["Ruim"]["worst_moments"][0]["console"].startswith("demo_gototick ")


def test_filtro_de_jogador():
    rep = analyze(make_match(), CFG, player_filter="bo")
    assert [p["name"] for p in rep["players"]] == ["Bom"]
    with pytest.raises(ValueError):
        analyze(make_match(), CFG, player_filter="ninguem")
