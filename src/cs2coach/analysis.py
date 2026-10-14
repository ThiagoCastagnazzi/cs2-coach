"""Orquestra os detectores e gera o resultado por jogador.

Saída: `MatchReport`, um dicionário simples (serializável em JSON) que os
relatórios (terminal / HTML / JSON) apenas apresentam.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import DEFAULT_CONFIG, MS_PER_TICK, AnalysisConfig
from .detectors import accuracy, movement
from .detectors.duels import duel_stats
from .detectors.movement import (ATIROU_CEDO, CATEGORIES, COUNTER_STRAFE, EM_MOVIMENTO,
                                 GOOD, INACCURATE, LABELS, NO_AR, PAROU_DEVAGAR)
from .parsing import MatchData
from .weapons import display_name

TEAMS = {2: "T", 3: "CT"}


def _pct(n: float, d: float) -> float | None:
    return None if not d else round(100 * n / d, 1)


def _num(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else round(x, 1)


def enrich_shots(match: MatchData, cfg: AnalysisConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    """Roda todos os detectores sobre os tiros da partida."""
    shots = movement.classify_shots(match.shots, match.speeds, cfg)
    shots = accuracy.link_hits(shots, match.hurts)
    shots = accuracy.mark_deaths_after(shots, match.deaths)
    return shots


def player_stats(shots: pd.DataFrame, cfg: AnalysisConfig) -> dict[str, Any]:
    """Métricas de um jogador (ou de um grupo de jogadores) a partir dos tiros."""
    first = shots[shots["first_shot"]]
    n_first = len(first)

    dist = {c: _pct((first["category"] == c).sum(), n_first) or 0.0 for c in CATEGORIES}

    def hit_rate(df: pd.DataFrame) -> float | None:
        return _pct(df["hit"].sum(), len(df)) if len(df) else None

    good = first[first["category"].isin(GOOD)]
    bad = first[first["category"].isin(INACCURATE)]
    ran = first[first["category"].isin([COUNTER_STRAFE, PAROU_DEVAGAR])]
    cs = first[first["category"] == COUNTER_STRAFE]

    return {
        "shots_total": int(len(shots)),
        "first_shots": int(n_first),
        "hits_total": int(shots["hit"].sum()),
        "accuracy_all": hit_rate(shots),
        "first_shot_accuracy": hit_rate(first),
        "first_shot_hs": _pct(first["headshot_hit"].sum(), n_first),
        "first_shot_dist": dist,
        "hit_when_stopped": hit_rate(good),
        "hit_when_moving": hit_rate(bad),
        "stopped_n": int(len(good)),
        "moving_n": int(len(bad)),
        # Entre as vezes que vinha correndo e parou: quantas foram counter-strafe?
        "counter_strafe_rate": _pct(len(cs), len(ran)),
        "counter_strafe_n": int(len(ran)),
        "stop_time_ms": _num(cs["stop_ticks"].median() * MS_PER_TICK) if len(cs) else None,
        "slow_stop_time_ms": _num(first.loc[first["category"] == PAROU_DEVAGAR, "stop_ticks"].median()
                                  * MS_PER_TICK) if (first["category"] == PAROU_DEVAGAR).any() else None,
        "wait_after_stop_ms": _num(ran["wait_ticks"].median() * MS_PER_TICK) if len(ran) else None,
        "inaccurate_all_pct": _pct(shots["category"].isin(INACCURATE).sum(), len(shots)),
    }


def weapon_breakdown(shots: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    for w, g in shots.groupby("weapon"):
        first = g[g["first_shot"]]
        rows.append({
            "weapon": display_name(w),
            "shots": int(len(g)),
            "first_shots": int(len(first)),
            "first_shot_accuracy": _pct(first["hit"].sum(), len(first)),
            "moving_first_pct": _pct(first["category"].isin(INACCURATE).sum(), len(first)),
        })
    return sorted(rows, key=lambda r: r["shots"], reverse=True)


def worst_moments(shots: pd.DataFrame, cfg: AnalysisConfig) -> list[dict[str, Any]]:
    """Primeiros tiros imprecisos que erraram — os que morreram logo depois primeiro."""
    cand = shots[shots["first_shot"] & shots["category"].isin(INACCURATE) & ~shots["hit"]].copy()
    cand = cand.sort_values(["died_after", "speed_ratio"], ascending=[False, False])
    out = []
    for r in cand.head(cfg.worst_moments).itertuples(index=False):
        out.append({
            "round": int(r.round),
            "tick": int(r.tick),
            "weapon": display_name(r.weapon),
            "category": r.category,
            "label": LABELS[r.category],
            "speed": math.ceil(float(r.speed)),
            "accurate_speed": math.floor(float(r.accurate_speed)),
            "died_after": bool(r.died_after),
            # 2 s antes para dar contexto ao rever
            "console": f"demo_gototick {max(0, int(r.tick) - 128)}",
        })
    return out


def diagnostics(me: dict[str, Any], lobby: dict[str, Any], cfg: AnalysisConfig) -> list[dict[str, str]]:
    """Transforma números em feedback. severity: good | warning | critical."""
    out: list[dict[str, str]] = []
    if me["first_shots"] < cfg.min_samples:
        return [{"severity": "warning", "title": "Amostra pequena",
                 "text": f"Só {me['first_shots']} primeiros tiros nesta demo. "
                         "Analise mais partidas para ter conclusões confiáveis."}]

    d = me["first_shot_dist"]
    moving = d[EM_MOVIMENTO] + d[ATIROU_CEDO] + d[NO_AR]
    lobby_moving = (lobby["first_shot_dist"][EM_MOVIMENTO] + lobby["first_shot_dist"][ATIROU_CEDO]
                    + lobby["first_shot_dist"][NO_AR])

    hs, hm = me["hit_when_stopped"], me["hit_when_moving"]
    gap = f" Seu primeiro tiro acerta {hs:.0f}% parado vs {hm:.0f}% em movimento." if hs is not None and hm is not None else ""

    if moving >= 30:
        sev = "critical"
    elif moving >= 15:
        sev = "warning"
    else:
        sev = "good"
    out.append({
        "severity": sev,
        "title": "Tiros em movimento",
        "text": f"{moving:.0f}% dos seus primeiros tiros saíram imprecisos por movimento "
                f"(lobby: {lobby_moving:.0f}%).{gap}",
    })

    if d[ATIROU_CEDO] >= 8:
        out.append({
            "severity": "warning" if d[ATIROU_CEDO] < 15 else "critical",
            "title": "Atirando antes de terminar a parada",
            "text": f"Em {d[ATIROU_CEDO]:.0f}% dos primeiros tiros você já estava parando, mas clicou "
                    "antes de ficar preciso. Espere ~1 tick a mais: o timing é 'parar → clicar', não junto.",
        })

    csr = me["counter_strafe_rate"]
    if csr is not None and me["counter_strafe_n"] >= 5:
        if csr < 50:
            sev = "critical"
        elif csr < 75:
            sev = "warning"
        else:
            sev = "good"
        slow = f" Quando só solta a tecla, leva ~{me['slow_stop_time_ms']:.0f} ms para parar." if me["slow_stop_time_ms"] else ""
        fast = f" Seu counter-strafe leva ~{me['stop_time_ms']:.0f} ms." if me["stop_time_ms"] else ""
        out.append({
            "severity": sev,
            "title": "Counter-strafe",
            "text": f"Das vezes que você vinha correndo e parou para atirar, {csr:.0f}% foram counter-strafe "
                    f"(lobby: {lobby['counter_strafe_rate'] or 0:.0f}%).{fast}{slow}",
        })

    if d[NO_AR] >= 3:
        out.append({
            "severity": "warning",
            "title": "Tiros no ar",
            "text": f"{d[NO_AR]:.0f}% dos primeiros tiros foram pulando/caindo. "
                    "Fora de jump-spots com AWP/scout, isso quase nunca compensa.",
        })

    order = {"critical": 0, "warning": 1, "good": 2}
    return sorted(out, key=lambda x: order[x["severity"]])


def build_match_duels(match: MatchData, map_file: Path, cfg: AnalysisConfig = DEFAULT_CONFIG) -> pd.DataFrame:
    """Tabela de duelos (`detectors/duels.py`) com a linha de visão da malha do mapa (`maps/<mapa>.cs2map`)."""
    from .detectors.duels import build_duels
    from .visibility import Visibility
    smokes = match.effects[match.effects["type"] == "smoke"] if match.effects is not None else None
    return build_duels(match.ticks, match.shots, match.deaths, match.rounds, Visibility.from_cs2map(map_file),
                       smokes, cfg, hurts=match.hurts)


def analyze(match: MatchData, cfg: AnalysisConfig = DEFAULT_CONFIG,
            player_filter: str | None = None, with_scene: bool = False,
            map_file: Path | None = None, duels: pd.DataFrame | None = None) -> dict[str, Any]:
    """with_scene=True inclui os dados do mapa 3D / replay (chave "scene"). Com `map_file` (.cs2map), calcula os
    duelos (CS-19): "duels" no topo (partida) e em cada jogador; sem ele, essas chaves vêm None. `duels` = a tabela
    já calculada (o visualizador calcula uma vez e usa aqui e no playback)."""
    shots = enrich_shots(match, cfg)
    lobby = player_stats(shots, cfg)
    if duels is None and map_file is not None and Path(map_file).exists() and match.ticks is not None:
        duels = build_match_duels(match, Path(map_file), cfg)

    players = match.players
    if player_filter:
        f = player_filter.lower()
        players = players[players["player"].str.lower().eq(f) | players["name"].str.lower().str.contains(f, regex=False)]
        if players.empty:
            names = ", ".join(match.players["name"].tolist())
            raise ValueError(f"Jogador '{player_filter}' não encontrado. Jogadores: {names}")

    results = []
    for p in players.itertuples(index=False):
        ps = shots[shots["player"] == p.player]
        st = player_stats(ps, cfg)
        results.append({
            "player": p.player,
            "name": p.name,
            "team": TEAMS.get(int(p.team), "?"),
            "stats": st,
            "diagnostics": diagnostics(st, lobby, cfg),
            "weapons": weapon_breakdown(ps),
            "worst_moments": worst_moments(ps, cfg),
            "duels": duel_stats(duels, p.player) if duels is not None else None,
        })

    scene = None
    if with_scene:
        from .replay import build_scene
        scene = build_scene(match, shots, [r["player"] for r in results])

    return {
        "scene": scene,
        "file": match.meta.get("file"),
        "map": match.map_name,
        "rounds": int(match.shots["round"].max()) if len(match.shots) else 0,
        "lobby": lobby,
        "labels": LABELS,
        "categories": CATEGORIES,
        "config": cfg.__dict__,
        "duels": duel_stats(duels) if duels is not None else None,
        "players": results,
    }
