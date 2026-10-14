"""Testes do exportador 3D (replay.py) com dados sintéticos."""

import base64
import zlib

import numpy as np
import pandas as pd

from cs2coach.analysis import enrich_shots
from cs2coach.parsing import MatchData
from cs2coach.replay import MISSING, RECORD_LEN, TRAIL_N, build_scene


def _unpack(b64: str) -> np.ndarray:
    return np.frombuffer(zlib.decompress(base64.b64decode(b64)), dtype="<i2")


def make_match() -> MatchData:
    rows = []
    for t in range(0, 600):
        # atirador (T) anda em X; inimigo (CT) parado em (1000, 0); um 2º inimigo morto
        rows.append((t, "a", 100.0 + t, 0.0, 0.0, 0.0, 90.0, 215.0 if t < 290 else 0.0, True, 2))
        rows.append((t, "b", 1000.0, 0.0, 0.0, 0.0, 180.0, 0.0, t < 300, 3))
        rows.append((t, "c", -500.0, 50.0, 0.0, 0.0, 0.0, 0.0, False, 3))
    ticks = pd.DataFrame(rows, columns=["tick", "player", "X", "Y", "Z", "pitch", "yaw", "speed", "alive", "team"])
    shots = pd.DataFrame({"tick": [300], "round": [1], "player": ["a"], "name": ["A"], "team": [2],
                          "weapon": ["weapon_ak47"], "scoped": [False], "airborne": [False],
                          "ducking": [False], "speed": [0.0]})
    hurts = pd.DataFrame({"tick": [300], "attacker": ["a"], "victim": ["b"], "weapon": ["ak47"],
                          "hitgroup": ["head"], "dmg_health": [100]})
    deaths = pd.DataFrame({"tick": [300], "victim": ["b"], "attacker": ["a"], "weapon": ["ak47"], "headshot": [True]})
    players = pd.DataFrame({"player": ["a", "b", "c"], "name": ["A", "B", "C"], "team": [2, 3, 3], "shots": [1, 0, 0]})
    return MatchData("de_test", shots, hurts, deaths, ticks[["tick", "player", "speed"]], players,
                     {"file": "x.dem"}, ticks=ticks)


def test_build_scene_layout_e_vitima():
    m = make_match()
    sc = build_scene(m, enrich_shots(m), ["a"])
    assert len(sc["shots"]) == 1
    f = dict(zip(sc["shot_fields"], sc["shots"][0]))
    assert f["hit"] == 1 and f["victim_slot"] == 0  # vítima morreu no tick do tiro, mas entra

    blob = _unpack(sc["blob"]).reshape(-1, RECORD_LEN)
    trail = blob[0, :TRAIL_N * 5].reshape(TRAIL_N, 5)
    shot_i = 128 // 2
    assert trail[shot_i, 0] == 400          # X do atirador no tick 300
    assert trail[shot_i, 3] == 9000         # yaw 90° * 100

    # o inimigo morto ("c") não aparece; slot 1 vazio
    enemies = blob[0, TRAIL_N * 5 + sc["layout"]["speed_n"]:].reshape(5, -1, 3)
    assert enemies[0, 0, 0] == 1000
    assert (enemies[1] == MISSING).all()


def test_map_cloud_so_posicoes_vivas():
    m = make_match()
    sc = build_scene(m, enrich_shots(m), ["a"])
    cloud = _unpack(sc["map"]["data"]).reshape(-1, 4)
    assert sc["map"]["n"] == len(cloud)
    # "c" nunca esteve vivo em X=-500: não pode haver voxel lá
    assert not (cloud[:, 0] < 0).any()
