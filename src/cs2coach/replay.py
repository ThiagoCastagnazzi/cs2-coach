"""Dados para a visualização 3D (mapa + replay de cada primeiro tiro).

Gera um dicionário compacto que o relatório HTML desenha com three.js:

- map:   "nuvem" do mapa = todas as posições por onde algum jogador vivo passou,
         agrupadas em voxels de 16 u. Sem precisar de arquivos do mapa, o chão
         jogável aparece sozinho.
- shots: metadados de cada primeiro tiro (quem, round, categoria, acerto...).
- blob:  para cada tiro, um bloco de int16 de tamanho fixo com a trilha do
         atirador, a curva de velocidade e a posição dos inimigos.

Os blocos binários vão comprimidos (zlib) e em base64; o navegador descompacta
com DecompressionStream('deflate'). Isso deixa o HTML ~5x menor que JSON puro.

Layout de cada tiro no blob (int16, little-endian), ver `RECORD_LEN`:
    trilha   : TRAIL_N amostras × [X, Y, Z, yaw*100, pitch*100]   (ticks -128..+16, passo 2)
    velocid. : SPEED_N amostras × [speed]                          (ticks -48..+8, passo 1)
    inimigos : MAX_ENEMIES × ENEMY_N amostras × [X, Y, Z]          (ticks -128..+16, passo 4)
Valores ausentes (morto / sem dado) = -32768.
"""

from __future__ import annotations

import base64
import zlib
from typing import Any

import numpy as np
import pandas as pd

from .detectors.movement import CATEGORIES
from .weapons import display_name

MISSING = -32768
TRAIL_OFFSETS = np.arange(-128, 17, 2)
SPEED_OFFSETS = np.arange(-48, 9, 1)
ENEMY_OFFSETS = np.arange(-128, 17, 4)
MAX_ENEMIES = 5
TRAIL_N, SPEED_N, ENEMY_N = len(TRAIL_OFFSETS), len(SPEED_OFFSETS), len(ENEMY_OFFSETS)
RECORD_LEN = TRAIL_N * 5 + SPEED_N + MAX_ENEMIES * ENEMY_N * 3
VOXEL = 16


def _pack(arr: np.ndarray) -> str:
    return base64.b64encode(zlib.compress(arr.astype("<i2").tobytes(), 6)).decode("ascii")


def _i16(x: np.ndarray, scale: float = 1.0) -> np.ndarray:
    out = np.round(np.asarray(x, dtype=np.float64) * scale)
    out = np.where(np.isfinite(out), np.clip(out, -32767, 32767), MISSING)
    return out.astype(np.int16)


class _TickGrid:
    """Estado dos jogadores em arrays [jogador, tick] para fatiar rápido."""

    def __init__(self, ticks: pd.DataFrame):
        self.players = list(ticks["player"].unique())
        self.idx = {p: i for i, p in enumerate(self.players)}
        n_t = int(ticks["tick"].max()) + 1
        shape = (len(self.players), n_t)
        pi = ticks["player"].map(self.idx).to_numpy()
        ti = ticks["tick"].to_numpy()
        self.n_t = n_t

        def grid(col, fill=np.nan, dtype=np.float32):
            g = np.full(shape, fill, dtype=dtype)
            g[pi, ti] = ticks[col].to_numpy()
            return g

        self.X, self.Y, self.Z = grid("X"), grid("Y"), grid("Z")
        self.yaw, self.pitch, self.speed = grid("yaw"), grid("pitch"), grid("speed")
        self.alive = grid("alive", False, bool)
        self.alive_f = self.alive.astype(np.float32)
        self.team = grid("team", 0, np.int8)

    def sample(self, arr: np.ndarray, p: int, ticks: np.ndarray) -> np.ndarray:
        ok = (ticks >= 0) & (ticks < self.n_t)
        out = np.full(len(ticks), np.nan, dtype=np.float64)
        out[ok] = arr[p, ticks[ok]]
        return out


def build_map_cloud(ticks: pd.DataFrame) -> dict[str, Any]:
    alive = ticks[ticks["alive"]]
    q = np.stack([
        np.floor(alive["X"].to_numpy() / VOXEL),
        np.floor(alive["Y"].to_numpy() / VOXEL),
        np.floor(alive["Z"].to_numpy() / VOXEL),
    ], axis=1)
    q = q[np.isfinite(q).all(axis=1)].astype(np.int32)
    vox, counts = np.unique(q, axis=0, return_counts=True)
    centers = (vox * VOXEL + VOXEL / 2).astype(np.int16)
    dens = np.clip(np.round(np.log1p(counts) / np.log1p(counts.max()) * 255), 1, 255).astype(np.int16)
    flat = np.concatenate([centers, dens[:, None]], axis=1).ravel()
    return {
        "n": int(len(vox)),
        "voxel": VOXEL,
        "data": _pack(flat),  # [x, y, z, densidade 0..255] por voxel
        "bounds": {
            "min": [int(v) for v in centers.min(axis=0)],
            "max": [int(v) for v in centers.max(axis=0)],
        },
    }


def build_scene(match, shots: pd.DataFrame, player_keys: list[str]) -> dict[str, Any] | None:
    """`shots` já enriquecido pelos detectores (ver analysis.enrich_shots)."""
    if match.ticks is None or match.ticks.empty:
        return None
    grid = _TickGrid(match.ticks)

    first = shots[shots["first_shot"] & shots["player"].isin(player_keys)].sort_values("tick")
    names = match.players.set_index("player")["name"].to_dict()
    weapons = sorted(first["weapon"].unique().tolist())
    w_idx = {w: i for i, w in enumerate(weapons)}
    c_idx = {c: i for i, c in enumerate(CATEGORIES)}
    p_list = [p for p in player_keys if p in grid.idx]
    p_idx = {p: i for i, p in enumerate(p_list)}

    victims = {}
    if not match.hurts.empty:
        for a, t, v in zip(match.hurts["attacker"], match.hurts["tick"], match.hurts["victim"]):
            victims.setdefault((a, int(t)), v)

    meta, blob = [], np.full((len(first), RECORD_LEN), MISSING, dtype=np.int16)
    for row_i, r in enumerate(first.itertuples(index=False)):
        if r.player not in grid.idx or r.player not in p_idx:
            continue
        gi, t = grid.idx[r.player], int(r.tick)
        rec = blob[row_i]
        pos = 0

        tt = t + TRAIL_OFFSETS
        trail = np.stack([
            _i16(grid.sample(grid.X, gi, tt)), _i16(grid.sample(grid.Y, gi, tt)),
            _i16(grid.sample(grid.Z, gi, tt)),
            _i16(grid.sample(grid.yaw, gi, tt), 100), _i16(grid.sample(grid.pitch, gi, tt), 100),
        ], axis=1)
        rec[pos:pos + TRAIL_N * 5] = trail.ravel()
        pos += TRAIL_N * 5

        rec[pos:pos + SPEED_N] = _i16(grid.sample(grid.speed, gi, t + SPEED_OFFSETS))
        pos += SPEED_N

        # Inimigos vivos no tick do tiro, do mais perto para o mais longe.
        # Usa o tick anterior: num tiro que mata, a vítima já aparece morta no tick t.
        tp = min(max(t - 1, 0), grid.n_t - 1)
        my_team = grid.team[gi, tp]
        victim_key = victims.get((r.player, t))
        cand = []
        for pj in range(len(grid.players)):
            if pj == gi or not grid.alive[pj, tp]:
                continue
            tj = grid.team[pj, tp]
            if tj not in (2, 3) or tj == my_team:
                continue
            d = np.hypot(grid.X[pj, tp] - grid.X[gi, tp], grid.Y[pj, tp] - grid.Y[gi, tp])
            if grid.players[pj] == victim_key:
                d = -1.0  # a vítima sempre entra (e primeiro)
            cand.append((d, pj))
        cand.sort()
        victim_slot = -1
        et = t + ENEMY_OFFSETS
        for slot, (_, pj) in enumerate(cand[:MAX_ENEMIES]):
            alive = grid.sample(grid.alive_f, pj, et) > 0
            xs = np.where(alive, grid.sample(grid.X, pj, et), np.nan)
            ys = np.where(alive, grid.sample(grid.Y, pj, et), np.nan)
            zs = np.where(alive, grid.sample(grid.Z, pj, et), np.nan)
            e = np.stack([_i16(xs), _i16(ys), _i16(zs)], axis=1).ravel()
            start = pos + slot * ENEMY_N * 3
            rec[start:start + ENEMY_N * 3] = e
            if victim_key is not None and grid.players[pj] == victim_key:
                victim_slot = slot

        meta.append([
            p_idx[r.player], int(r.round), t, c_idx[r.category], int(bool(r.hit)),
            int(bool(r.died_after)), w_idx[r.weapon], round(float(r.speed)),
            round(float(r.accurate_speed)), round(float(r.max_speed)),
            None if pd.isna(r.stop_ticks) else int(r.stop_ticks),
            None if pd.isna(r.wait_ticks) else int(r.wait_ticks),
            victim_slot, int(r.damage), int(bool(r.headshot_hit)), int(row_i),
        ])

    return {
        "map": build_map_cloud(match.ticks),
        "players": [{"key": p, "name": names.get(p, p)} for p in p_list],
        "weapons": [display_name(w) for w in weapons],
        "categories": CATEGORIES,
        "shot_fields": ["player", "round", "tick", "category", "hit", "died_after", "weapon",
                        "speed", "accurate_speed", "max_speed", "stop_ticks", "wait_ticks",
                        "victim_slot", "damage", "headshot", "record"],
        "shots": meta,
        "layout": {
            "record_len": RECORD_LEN, "trail_n": TRAIL_N, "speed_n": SPEED_N,
            "enemy_n": ENEMY_N, "max_enemies": MAX_ENEMIES, "missing": MISSING,
            "trail_offsets": [int(TRAIL_OFFSETS[0]), int(TRAIL_OFFSETS[1] - TRAIL_OFFSETS[0])],
            "speed_offsets": [int(SPEED_OFFSETS[0]), 1],
            "enemy_offsets": [int(ENEMY_OFFSETS[0]), int(ENEMY_OFFSETS[1] - ENEMY_OFFSETS[0])],
        },
        "blob": _pack(blob.ravel()),
    }
