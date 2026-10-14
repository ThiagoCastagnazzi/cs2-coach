"""Testes da linha de visão (visibility.py) com malhas sintéticas."""

import json
import struct
import zlib

import numpy as np
import pandas as pd
import pytest

import cs2coach.visibility as V
from cs2coach.visibility import Visibility, chest, eye, through_smoke

PAREDE = np.array([[[0, -100, -100], [0, 100, -100], [0, 100, 100]],
                   [[0, -100, -100], [0, 100, 100], [0, -100, 100]]], np.float32)   # quadrado no plano x = 0


def test_parede_bloqueia_so_o_que_atravessa():
    v = Visibility(PAREDE)
    a = [[-50, 0, 0], [-50, 0, 0], [-50, 0, 0], [-50, 0, 150], [10, 0, 0], [-50, 0, 0]]
    b = [[50, 0, 0], [-10, 0, 0], [50, 90, 90], [50, 0, 150], [50, 0, 0], [-50, 0, 0]]
    assert v.blocked(a, b).tolist() == [True, False, True, False, False, False]
    assert v.visible(a, b).tolist() == [False, True, False, True, True, True]


def test_ponta_encostada_na_parede_nao_conta():
    """O primeiro e o último `EPS` do segmento ficam de fora (olho/alvo encostado na parede)."""
    v = Visibility(PAREDE)
    assert not v.blocked([[-0.5, 0, 0]], [[-50, 0, 0]])[0]
    assert v.blocked([[-5, 0, 0]], [[5, 0, 0]])[0]


def _forca_bruta(tris, a, b):
    """Raio × todos os triângulos, sem BVH (mesma conta do Möller–Trumbore, com as mesmas pontas)."""
    out = np.zeros(len(a), bool)
    v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    for i, (p, q) in enumerate(zip(a, b)):
        d = q - p
        n = np.linalg.norm(d)
        if n <= 2 * V.EPS:
            continue
        h = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(det) > 1e-9
        inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        s = p - v0
        u = np.einsum("ij,ij->i", s, h) * inv
        qq = np.cross(s, e1)
        w = (qq @ d) * inv
        t = np.einsum("ij,ij->i", e2, qq) * inv
        out[i] = (ok & (u >= 0) & (w >= 0) & (u + w <= 1) & (t >= V.EPS / n) & (t <= 1 - V.EPS / n)).any()
    return out


@pytest.mark.parametrize("n_tris", [37, 3000])
def test_bvh_igual_a_forca_bruta(n_tris):
    """Cena aleatória: a BVH (com o corte e as rodadas da mais perto para a mais longe) dá o mesmo que testar tudo.
    3000 triângulos = 375 folhas, profundidade 9 > `CUT_DEPTH`: passa pelas duas fases da consulta."""
    rng = np.random.default_rng(n_tris)
    centro = rng.uniform(-2000, 2000, (n_tris, 1, 3))
    tris = (centro + rng.normal(0, 60 * np.sqrt(3000 / n_tris), (n_tris, 3, 3))).astype(np.float32)   # mesma área total
    a = rng.uniform(-2200, 2200, (1500, 3)).astype(np.float32)
    b = (a + rng.normal(0, 900, (1500, 3))).astype(np.float32)
    v = Visibility(tris)
    esperado = _forca_bruta(tris.astype(np.float64), a.astype(np.float64), b.astype(np.float64))
    assert 0.05 < esperado.mean() < 0.95                       # a cena tem raios livres e bloqueados
    assert np.array_equal(v.blocked(a, b), esperado)


def test_lotes_dao_o_mesmo_resultado(monkeypatch):
    rng = np.random.default_rng(1)
    tris = rng.uniform(-500, 500, (400, 3, 3)).astype(np.float32)
    a, b = rng.uniform(-600, 600, (300, 3)), rng.uniform(-600, 600, (300, 3))
    inteiro = Visibility(tris).blocked(a, b)
    monkeypatch.setattr(V, "BATCH", 7)
    assert np.array_equal(Visibility(tris).blocked(a, b), inteiro)


def test_olho_e_peito_abaixam_ao_agachar():
    assert eye(10, 20, 30).tolist() == [10, 20, 94]
    assert eye([0, 0], [0, 0], [0, 0], [0.0, 1.0])[:, 2].tolist() == [64, 46]
    em_pe, agachado = chest(0, 0, 0, 0.0)[2], chest(0, 0, 0, 1.0)[2]
    assert eye(0, 0, 0)[2] > em_pe > agachado > 0


def test_smoke_tapa_so_enquanto_dura():
    smokes = pd.DataFrame({"start": [100], "end": [200], "X": [0.0], "Y": [0.0], "Z": [0.0]})
    a = [[-500, 0, 60]] * 3 + [[-500, 400, 60]]
    b = [[500, 0, 60]] * 3 + [[500, 400, 60]]
    ticks = [150, 50, 250, 150]                                 # dentro, antes, depois, longe da nuvem
    assert through_smoke(a, b, ticks, smokes).tolist() == [True, False, False, False]
    assert not through_smoke(a, b, ticks, smokes.iloc[:0]).any()


def test_le_o_cs2map(tmp_path):
    """`from_cs2map` lê o mesmo formato que o `mapgeo.bake` grava."""
    pos = np.array([[0, -100, -100], [0, 100, -100], [0, 100, 100], [0, -100, 100]], "<i2")
    idx = np.array([[0, 1, 2], [0, 2, 3]], "<u4")
    h = json.dumps({"format": "cs2map", "vertices": 4, "triangles": 2}).encode()
    raw = struct.pack("<I", len(h)) + h + pos.tobytes() + np.zeros(4, np.uint8).tobytes() + idx.tobytes()
    (tmp_path / "m.cs2map").write_bytes(zlib.compress(raw))
    v = Visibility.from_cs2map(tmp_path / "m.cs2map")
    assert v.n_triangles == 2
    assert v.blocked([[-50, 0, 0], [-50, 0, 0]], [[50, 0, 0], [50, 0, 300]]).tolist() == [True, False]
