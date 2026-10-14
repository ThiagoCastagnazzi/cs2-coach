"""Testes do coach (coach.py) com uma Claude API simulada: nada sai para a rede."""

import json
from types import SimpleNamespace

import pytest

from cs2coach import coach as C
from cs2coach.analysis import analyze
from cs2coach.report.html import render_html
from tests.test_replay import make_match

RESPOSTA = {
    "resumo": "Você atira andando demais.",
    "prioridades": [
        {"titulo": "Pare antes de atirar", "por_que": "O 1º tiro em movimento quase nunca acerta.",
         "evidencia": "100% dos seus primeiros tiros saíram parados.", "exercicios": ["aim_botz: 200 tiros parados"],
         "rever": [{"comando": "demo_gototick 172", "o_que_olhar": "o clique"},
                   {"comando": "demo_gototick 999999", "o_que_olhar": "tick inventado"}]},
    ],
    "plano_de_treino": ["10 min de deathmatch só com counter-strafe"],
}


class FakeClient:
    """Mesmo formato do `anthropic.Anthropic().beta.messages.create`: guarda o pedido, devolve a resposta pronta."""

    def __init__(self, text=None, stop_reason="end_turn"):
        self.calls = []
        self._resp = SimpleNamespace(stop_reason=stop_reason, model="claude-opus-5-5",
                                     content=[SimpleNamespace(type="thinking", thinking=""),
                                              SimpleNamespace(type="text", text=text or json.dumps(RESPOSTA))])
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return self._resp


@pytest.fixture
def report():
    r = analyze(make_match(), player_filter="A")
    # um momento para rever conhecido (a partida sintética não tem tiro impreciso)
    r["players"][0]["worst_moments"] = [{"round": 1, "tick": 300, "weapon": "AK-47", "category": "EM_MOVIMENTO",
                                         "label": "Em movimento", "speed": 200, "accurate_speed": 73,
                                         "died_after": True, "console": "demo_gototick 172"}]
    return r


def test_pedido_vai_sem_steamid_e_com_schema(report):
    cli = FakeClient()
    C.coach(report, client=cli)
    kw = cli.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] == C.MAX_TOKENS
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": C.SCHEMA}
    assert kw["output_config"]["effort"] == "high"
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    payload = json.loads(kw["messages"][0]["content"])
    assert payload["jogador"]["nick"] == "A"
    assert payload["jogador"]["momentos_para_rever"][0]["comando"] == "demo_gototick 172"
    texto = kw["messages"][0]["content"]
    assert '"a"' not in texto.replace('"A"', "") and "x.dem" not in texto      # sem chave do jogador nem arquivo


def test_resposta_vira_dicionario_e_tick_inventado_sai(report):
    out = C.coach(report, client=FakeClient())
    assert (out["player"], out["nick"], out["model"]) == ("a", "A", "claude-opus-5-5")
    assert out["resumo"] == RESPOSTA["resumo"] and out["plano_de_treino"] == RESPOSTA["plano_de_treino"]
    assert [r["comando"] for r in out["prioridades"][0]["rever"]] == ["demo_gototick 172"]


@pytest.mark.parametrize("cli,msg", [(FakeClient(stop_reason="refusal"), "recusou"),
                                     (FakeClient(stop_reason="max_tokens"), "cortada"),
                                     (FakeClient(text="{quebrado"), "JSON inválido")])
def test_falhas_viram_coacherror(report, cli, msg):
    with pytest.raises(C.CoachError, match=msg):
        C.coach(report, client=cli)


def test_um_jogador_por_vez():
    r = analyze(make_match())                                  # 3 jogadores, sem filtro
    with pytest.raises(C.CoachError, match="-p"):
        C.pick_player(r)
    assert C.pick_player(r, "b")["name"] == "B"                 # chave ou parte do nick


def test_secao_coach_no_html(report):
    report["coach"] = C.coach(report, client=FakeClient())
    report["coach"]["resumo"] = "<script>alert(1)</script> Você atira andando."
    html = render_html(report)
    assert 'aria-label="Feedback do coach"' in html and "Pare antes de atirar" in html
    assert "<code>demo_gototick 172</code>" in html and "999999" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>alert(1)" not in html   # texto da API escapado
    report["coach"] = None
    assert 'aria-label="Feedback do coach"' not in render_html(report)


def test_mensagens_de_erro_em_portugues():
    sem_chave = TypeError("Could not resolve authentication method. Expected one of api_key...")
    assert "ANTHROPIC_API_KEY" in C.explain_api_error(sem_chave)
    assert C.explain_api_error(ValueError("x")).startswith("Falha ao chamar a Claude API")


def test_comando_coach_na_cli():
    from cs2coach.cli import build_parser
    a = build_parser().parse_args(["coach", "x.dem", "-p", "nick"])
    b = build_parser().parse_args(["analyze", "x.dem"])
    assert a.coach is True and b.coach is False and a.func is b.func
