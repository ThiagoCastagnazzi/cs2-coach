"""Coach com a Claude API (CS-10).

Recebe o relatório do `analysis.analyze` (o mesmo dicionário do terminal/HTML/JSON), manda para a Claude API só o
resumo do jogador analisado (nick, métricas, diagnósticos, momentos para rever, duelos e o lobby para comparar — sem
SteamID nem caminho de arquivo) e devolve o feedback de coach em português, em JSON validado por schema:
resumo, 3 prioridades (por que importam, evidência, exercícios, momentos para rever) e um plano de treino.

A chave vem do ambiente (`ANTHROPIC_API_KEY`, ou o login do `ant auth login`); nunca vai para arquivo.
"""
from __future__ import annotations

import json
from typing import Any

MODEL = "claude-opus-5-5"
EFFORT = "high"            # análise com números e comparação com o lobby: vale mais que o padrão (medium) do modelo
MAX_TOKENS = 16000
# Se o modelo recusar por política, o servidor tenta outro modelo na mesma chamada (escolhe pela categoria).
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """Você é um coach de Counter-Strike 2 que analisa a mecânica de um jogador a partir de métricas tiradas \
da demo de uma partida. Escreva em português do Brasil, direto e concreto, falando com o jogador ("você").

O que vem nos dados:
- `jogador.stats`: primeiros tiros de cada rajada (o que mais mede a mecânica). `first_shot_dist` = % de primeiros \
tiros em cada situação: PARADO e COUNTER_STRAFE são bons; PAROU_DEVAGAR = parou soltando a tecla (sem counter-strafe); \
ATIROU_CEDO = clicou antes de terminar de parar; EM_MOVIMENTO = atirou andando; NO_AR = pulando. \
`hit_when_stopped`/`hit_when_moving` = acerto do 1º tiro parado × em movimento; `counter_strafe_rate` = % das paradas \
feitas com counter-strafe; tempos em ms. Percentuais vão de 0 a 100; `null` = sem amostra.
- `lobby`: as mesmas métricas dos 10 jogadores da partida, para comparar.
- `jogador.diagnosticos`: o que a análise automática já apontou.
- `jogador.momentos_para_rever`: tiros que deram errado, com o comando do console (`demo_gototick`) que volta 2 s antes.
- `jogador.duelos` (pode faltar): duelos com o inimigo à vista, % vencidos, % em que viu primeiro.

Monte exatamente 3 prioridades, da que mais custa rounds para a que menos. Cada uma precisa se apoiar em números \
dos dados (cite-os e compare com o lobby quando fizer sentido) — não invente métricas que não estão lá. Exercícios \
concretos e curtos (mapas de treino como aim_botz e Yprac, deathmatch com um foco, rotina de counter-strafe), com \
quantidade ou tempo. Em `rever`, use só comandos que aparecem em `momentos_para_rever`, copiados exatamente; se nenhum \
servir para a prioridade, deixe a lista vazia. Se a amostra for pequena, diga isso no resumo."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string"},
        "prioridades": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "por_que": {"type": "string"},
                    "evidencia": {"type": "string"},
                    "exercicios": {"type": "array", "items": {"type": "string"}},
                    "rever": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"comando": {"type": "string"}, "o_que_olhar": {"type": "string"}},
                            "required": ["comando", "o_que_olhar"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["titulo", "por_que", "evidencia", "exercicios", "rever"],
                "additionalProperties": False,
            },
        },
        "plano_de_treino": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resumo", "prioridades", "plano_de_treino"],
    "additionalProperties": False,
}


class CoachError(RuntimeError):
    """Falha que o usuário consegue entender (sem chave, recusa, resposta cortada...)."""


def pick_player(report: dict, player: str | None = None) -> dict:
    """O jogador do relatório: o único, ou o que bate com `player` (chave ou parte do nick)."""
    players = report.get("players") or []
    if player:
        f = player.lower()
        players = [p for p in players if p["player"].lower() == f or f in p["name"].lower()]
    if len(players) != 1:
        nomes = ", ".join(p["name"] for p in report.get("players") or [])
        raise CoachError("O coach analisa um jogador por vez: use -p com o seu nick (ou crie jogador.txt). "
                         f"Jogadores: {nomes}")
    return players[0]


def build_payload(report: dict, player: dict) -> dict:
    """O que vai para a API: só o necessário, sem SteamID e sem caminho de arquivo."""
    moments = [{"round": m["round"], "arma": m["weapon"], "situacao": m["label"], "velocidade": m["speed"],
                "limite_preciso": m["accurate_speed"], "morreu_logo_depois": m["died_after"],
                "comando": m["console"]} for m in player.get("worst_moments", [])]
    out = {
        "mapa": report.get("map"),
        "rounds": report.get("rounds"),
        "jogador": {
            "nick": player["name"],
            "time": player.get("team"),
            "stats": player["stats"],
            "diagnosticos": [{"gravidade": d["severity"], "titulo": d["title"], "texto": d["text"]}
                             for d in player.get("diagnostics", [])],
            "armas": player.get("weapons", []),
            "momentos_para_rever": moments,
        },
        "lobby": report.get("lobby"),
    }
    if player.get("duels"):
        out["jogador"]["duelos"] = player["duels"]
    return out


def _text(response) -> str:
    for block in response.content:
        if block.type == "text":
            return block.text
    raise CoachError("A resposta da Claude API veio sem texto.")


def coach(report: dict, player: str | None = None, client=None) -> dict:
    """Pede o feedback à Claude API e devolve o dicionário do schema + `player`, `nick` e `model`.

    `client` = um `anthropic.Anthropic` (ou um objeto com o mesmo `beta.messages.create`, nos testes)."""
    p = pick_player(report, player)
    payload = build_payload(report, p)
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM,
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)}],
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise CoachError("A Claude API recusou gerar o feedback para esta partida.")
    if response.stop_reason == "max_tokens":
        raise CoachError("A resposta da Claude API foi cortada no limite de tokens.")
    try:
        data = json.loads(_text(response))
    except json.JSONDecodeError as e:
        raise CoachError(f"A Claude API devolveu um JSON inválido ({e}).") from e
    # só comandos que existem nos momentos enviados (o modelo não inventa tick)
    allowed = {m["comando"] for m in payload["jogador"]["momentos_para_rever"]}
    for pr in data["prioridades"]:
        pr["rever"] = [r for r in pr["rever"] if r["comando"].strip() in allowed]
    return {"player": p["player"], "nick": p["name"], "model": getattr(response, "model", MODEL), **data}


def explain_api_error(e: Exception) -> str:
    """Mensagem em português para os erros do SDK (sem chave, chave inválida, limite, rede)."""
    import anthropic
    if isinstance(e, anthropic.AuthenticationError):
        return "Chave da Claude API inválida. Confira a variável ANTHROPIC_API_KEY."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "A chave da Claude API não tem permissão para este modelo."
    if isinstance(e, anthropic.RateLimitError):
        return "Limite de uso da Claude API atingido. Tente de novo em alguns minutos."
    if isinstance(e, anthropic.APIConnectionError):
        return "Sem conexão com a Claude API. Confira a internet."
    if isinstance(e, anthropic.APIStatusError):
        return f"Erro da Claude API ({e.status_code}): {e.message}"
    if "authentication" in str(e).lower() or "api_key" in str(e).lower():
        return ("Sem chave da Claude API. Defina ANTHROPIC_API_KEY (set ANTHROPIC_API_KEY=sk-ant-... no cmd) "
                "e rode de novo.")
    return f"Falha ao chamar a Claude API: {e}"
