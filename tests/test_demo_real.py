"""Teste de integração: roda só se houver alguma .dem em demos/."""

from pathlib import Path

import pytest

DEMOS = sorted((Path(__file__).parent.parent / "demos").glob("*.dem"))


@pytest.mark.skipif(not DEMOS, reason="coloque uma .dem em demos/ para rodar")
def test_demo_real_roda_e_liga_todo_dano():
    from cs2coach.analysis import analyze, enrich_shots
    from cs2coach.parsing import load_demo

    match = load_demo(DEMOS[0])
    assert len(match.shots) > 0 and len(match.players) > 0

    shots = enrich_shots(match)
    # Todo dano de arma de fogo deve estar ligado a algum tiro
    assert shots["damage"].sum() == pytest.approx(match.hurts["dmg_health"].sum(), rel=0.02)

    rep = analyze(match)
    for p in rep["players"]:
        dist = p["stats"]["first_shot_dist"]
        assert sum(dist.values()) == pytest.approx(100, abs=0.5)
