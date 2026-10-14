"""Linha de visão com a geometria do mapa (CS-7).

Usa a malha extraída do CS2 (`maps/<mapa>.cs2map`, `mapgeo.py`) e responde, para muitos pares de pontos de uma vez,
se o segmento entre eles atravessa alguma parede. Sem biblioteca nova: BVH linear em numpy.

- **Construção:** triângulos ordenados pela curva de Morton do centroide, agrupados em folhas de `LEAF` triângulos;
  a árvore é binária completa sobre as folhas, montada de baixo para cima juntando as caixas de 2 em 2 (~2 s para
  1,6 M triângulos).
- **Consulta:** percurso em largura e vetorizado: a cada nível, todos os pares (raio, nó) testam a caixa do nó e os
  que passam descem para os 2 filhos; nas folhas, raio × triângulo (Möller–Trumbore). Os raios vão em lotes para a
  memória não crescer.

Posições em unidades do CS (X, Y, Z com Z para cima), as mesmas do `MatchData.ticks`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

LEAF = 8                 # triângulos por folha
BATCH = 8192             # raios por lote na consulta
CUT_DEPTH = 8            # subárvores de 2^8 folhas (2048 triângulos) são visitadas da mais perto para a mais longe
EPS = 1.0                # u: ignora o primeiro e o último 1 u do segmento (o chão sob o pé, a parede encostada)
EYE_HEIGHT = 64.0        # olho = Z + 64 − 18·duck (ver CLAUDE.md, "Fatos sobre demos")
DUCK_DROP = 18.0
CHEST_HEIGHT = 46.0      # peito ≈ 46 u em pé, cai junto com o olho ao agachar


def eye(x, y, z, duck=0.0) -> np.ndarray:
    """Posição do olho (n, 3) a partir da posição dos pés e do `duck` (0..1)."""
    x, y, z, duck = np.broadcast_arrays(*(np.asarray(v, np.float64) for v in (x, y, z, duck)))
    return np.stack([x, y, z + EYE_HEIGHT - DUCK_DROP * duck], axis=-1)


def chest(x, y, z, duck=0.0) -> np.ndarray:
    x, y, z, duck = np.broadcast_arrays(*(np.asarray(v, np.float64) for v in (x, y, z, duck)))
    return np.stack([x, y, z + CHEST_HEIGHT - DUCK_DROP * 0.7 * duck], axis=-1)


def _morton(c: np.ndarray) -> np.ndarray:
    """Código de Morton de 3 × 21 bits para pontos (n, 3) já normalizados em [0, 1]."""
    q = np.clip((c * (2 ** 21 - 1)).astype(np.uint64), 0, 2 ** 21 - 1)

    def spread(v):
        v = v & np.uint64(0x1FFFFF)
        v = (v | (v << np.uint64(32))) & np.uint64(0x1F00000000FFFF)
        v = (v | (v << np.uint64(16))) & np.uint64(0x1F0000FF0000FF)
        v = (v | (v << np.uint64(8))) & np.uint64(0x100F00F00F00F00F)
        v = (v | (v << np.uint64(4))) & np.uint64(0x10C30C30C30C30C3)
        v = (v | (v << np.uint64(2))) & np.uint64(0x1249249249249249)
        return v
    return spread(q[:, 0]) | (spread(q[:, 1]) << np.uint64(1)) | (spread(q[:, 2]) << np.uint64(2))


class Visibility:
    """BVH dos triângulos do mapa. `blocked(a, b)` diz quais segmentos a→b batem em alguma parede."""

    def __init__(self, tris: np.ndarray):
        tris = np.asarray(tris, np.float32).reshape(-1, 3, 3)
        if not len(tris):
            raise ValueError("mapa sem triângulos")
        cen = tris.mean(axis=1)
        lo, hi = cen.min(0), cen.max(0)
        order = np.argsort(_morton((cen - lo) / np.maximum(hi - lo, 1e-6)), kind="stable")
        n_leaves = -(-len(tris) // LEAF)
        depth = max(0, int(np.ceil(np.log2(n_leaves))))
        n_pad = 2 ** depth
        tris = tris[order]
        pad = n_pad * LEAF - len(tris)                     # completa as folhas repetindo o último triângulo
        if pad:
            tris = np.concatenate([tris, np.repeat(tris[-1:], pad, axis=0)])
        self.v0 = tris[:, 0]
        self.e1 = tris[:, 1] - tris[:, 0]
        self.e2 = tris[:, 2] - tris[:, 0]
        leaf = tris.reshape(n_pad, LEAF * 3, 3)
        mins, maxs = [leaf.min(axis=1)], [leaf.max(axis=1)]
        while len(mins[-1]) > 1:                            # sobe juntando as caixas de 2 em 2
            m, M = mins[-1], maxs[-1]
            mins.append(np.minimum(m[0::2], m[1::2]))
            maxs.append(np.maximum(M[0::2], M[1::2]))
        self.box_min = mins[::-1]                           # nível 0 = raiz ... nível `depth` = folhas
        self.box_max = maxs[::-1]
        self.depth = depth
        self.n_triangles = len(order)

    @classmethod
    def from_cs2map(cls, path: str | Path) -> Visibility:
        from .mapgeo import read_cs2map
        _, pos, _, idx = read_cs2map(Path(path))
        return cls(pos.astype(np.float32)[idx])

    def blocked(self, a, b) -> np.ndarray:
        """Para segmentos a[i]→b[i] (n, 3), True se algum triângulo corta o segmento (sem as pontas, `EPS`)."""
        a = np.asarray(a, np.float32).reshape(-1, 3)
        b = np.asarray(b, np.float32).reshape(-1, 3)
        out = np.zeros(len(a), bool)
        for s in range(0, len(a), BATCH):
            out[s:s + BATCH] = self._blocked(a[s:s + BATCH], b[s:s + BATCH])
        return out

    def visible(self, a, b) -> np.ndarray:
        return ~self.blocked(a, b)

    def _blocked(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        d = b - a
        length = np.linalg.norm(d, axis=1)
        ok = length > 2 * EPS
        t0 = np.where(ok, EPS / np.maximum(length, 1e-6), 0).astype(np.float32)
        t1 = np.where(ok, 1 - EPS / np.maximum(length, 1e-6), 0).astype(np.float32)
        with np.errstate(divide="ignore"):
            inv = (1.0 / d).astype(np.float32)             # ±inf nos eixos paralelos (o teste de caixa lida com isso)
        hit = np.zeros(len(a), bool)
        # 1) desce até o nível de corte guardando, para cada raio, as subárvores que ele cruza e onde entra nelas
        cut = max(0, self.depth - CUT_DEPTH)
        ray, node, tmin = self._descend(a, inv, t0, t1, np.flatnonzero(ok), np.zeros(int(ok.sum()), np.int64), 0, cut,
                                        expand=False)
        if not len(ray):
            return hit
        # 2) da subárvore mais perto para a mais longe, em rodadas (1ª, 2ª, 3ª–4ª, 5ª–8ª...): o raio sai na 1ª parede
        order = np.lexsort((tmin, ray))
        ray, node = ray[order], node[order]
        first = np.r_[0, np.flatnonzero(np.diff(ray)) + 1]
        rank = np.arange(len(ray)) - np.repeat(first, np.diff(np.r_[first, len(ray)]))
        lo_rank = 0
        while True:
            hi_rank = max(1, 2 * lo_rank)
            sel = (rank >= lo_rank) & (rank < hi_rank)
            if not sel.any():
                break
            sel &= ~hit[ray]
            r, n, _ = self._descend(a, inv, t0, t1, ray[sel], node[sel], cut + 1, self.depth, expand=True)
            if len(r):                                       # folhas: raio × os LEAF triângulos de cada uma
                tri = (n[:, None] * LEAF + np.arange(LEAF)).ravel()
                rr = np.repeat(r, LEAF)
                hit[rr[self._intersect(a[rr], d[rr], t0[rr], t1[rr], tri)]] = True
            lo_rank = hi_rank
        return hit

    def _descend(self, a, inv, t0, t1, ray, node, start, stop, expand):
        """Pares (raio, nó) que cruzam as caixas dos níveis `start` a `stop` (inclusive). `expand`: os nós recebidos são
        do nível `start` − 1 e descem já para os filhos."""
        tmin = np.zeros(len(ray), np.float32)
        for level in range(start, stop + 1):
            if level > start or expand:
                ray = np.repeat(ray, 2)
                node = np.stack([2 * node, 2 * node + 1], axis=1).ravel()
            if not len(ray):
                break
            lo = (self.box_min[level][node] - a[ray]) * inv[ray]
            hi = (self.box_max[level][node] - a[ray]) * inv[ray]
            with np.errstate(invalid="ignore"):              # 0 × inf quando o raio está no plano da caixa
                tmin = np.nanmax(np.minimum(lo, hi), axis=1)
                tmax = np.nanmin(np.maximum(lo, hi), axis=1)
            keep = (tmax >= np.maximum(tmin, t0[ray])) & (tmin <= t1[ray])
            ray, node, tmin = ray[keep], node[keep], tmin[keep]
        return ray, node, tmin

    def _intersect(self, o, d, t0, t1, tri) -> np.ndarray:
        """Möller–Trumbore vetorizado, para os dois lados do triângulo."""
        e1, e2 = self.e1[tri], self.e2[tri]
        p = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, p)
        good = np.abs(det) > 1e-9
        inv = np.where(good, 1.0 / np.where(good, det, 1), 0)
        s = o - self.v0[tri]
        u = np.einsum("ij,ij->i", s, p) * inv
        q = np.cross(s, e1)
        v = np.einsum("ij,ij->i", d, q) * inv
        t = np.einsum("ij,ij->i", e2, q) * inv
        return good & (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= t0) & (t <= t1)


SMOKE_RADIUS = 130.0     # u: a nuvem desenhada tem ~144 u de raio (CS-13); 130 = a parte que já tapa a visão
SMOKE_CENTER_Z = 60.0    # centro da nuvem acima do ponto de detonação (no chão)


def through_smoke(a, b, ticks, smokes) -> np.ndarray:
    """True quando o segmento a[i]→b[i] passa por uma smoke ativa no tick[i].

    `smokes` = linhas de `MatchData.effects` com `type == "smoke"` (`start`, `end`, `X`, `Y`, `Z`). A nuvem é uma
    esfera de `SMOKE_RADIUS`; o espalhamento real e o buraco de uma HE não estão na demo."""
    a = np.asarray(a, np.float64).reshape(-1, 3)
    b = np.asarray(b, np.float64).reshape(-1, 3)
    ticks = np.asarray(ticks)
    out = np.zeros(len(a), bool)
    for s in smokes.itertuples(index=False):
        act = np.flatnonzero((ticks >= s.start) & (ticks <= s.end) & ~out)
        if not len(act):
            continue
        c = np.array([s.X, s.Y, s.Z + SMOKE_CENTER_Z])
        p, ab = a[act], b[act] - a[act]
        t = np.clip(np.einsum("ij,ij->i", c - p, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-9), 0, 1)
        out[act[np.linalg.norm(p + ab * t[:, None] - c, axis=1) < SMOKE_RADIUS]] = True
    return out
