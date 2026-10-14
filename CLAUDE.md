# CS2 Coach

Ferramenta que lê **demos de CS2 (.dem)** e aponta **erros mecânicos** do jogador:
atirar em movimento, counter-strafe, timing de tiro, spray, crosshair placement,
peeks e sensibilidade. O objetivo é virar um "coach" automático: métricas
objetivas, comparação com o lobby e com pros, e feedback em linguagem natural
com o comando exato para rever cada erro dentro do jogo.

Este arquivo é a fonte de verdade do projeto: arquitetura, decisões, como rodar
e o roadmap. **Mantenha-o atualizado a cada fase entregue.**

---

## Status

| Fase | Escopo | Status |
|---|---|---|
| 1 | Parser + movimento no tiro / counter-strafe + acerto do 1º tiro + relatório | ✅ pronta |
| 1.5 | Relatório com **mapa 3D (three.js) + replay** de cada primeiro tiro | ✅ pronta |
| 1.6 | **Visualizador de demo** no navegador com o mapa real do seu CS2, visão do jogador e modo **"Meus erros"** | ✅ pronta |
| 2 | Crosshair placement + spray control | ⏳ próxima |
| 3 | Visibilidade, duelos e peeks (aberturas de pixel, wide swing, jiggle) | 🚧 linha de visão (CS-7) e duelos (CS-19) prontos |
| 4 | Sensibilidade + benchmark com demos de pro + modelo de chance de vencer duelo | 🔜 |
| 5 | Coach com LLM + download automático das demos + histórico multi-partida | 🚧 coach com a Claude API pronto (CS-10) |

---

## Como rodar (Windows)

### Requisitos
- Python **3.10+** ([python.org](https://www.python.org/downloads/), marque *Add python.exe to PATH*)
- Uma demo de CS2 (`.dem`)

### Instalação (uma vez)
Dê dois cliques em **`setup.bat`**. Ele cria o ambiente virtual `.venv` e instala tudo.

Ou manualmente, no terminal, dentro da pasta do projeto:
```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

### Analisar uma demo
1. Copie a demo para a pasta **`demos\`**.
2. Dê dois cliques em **`analisar.bat`**. Ele analisa a demo mais recente e abre o relatório no navegador.
   Você também pode **arrastar um `.dem` em cima do `analisar.bat`**.

Pela linha de comando (com o `.venv` ativado):
```bat
cs2coach players demos\partida.dem                 :: lista nicks e SteamIDs
cs2coach analyze demos\partida.dem -p "seu nick"    :: analisa só você
cs2coach analyze demos\partida.dem --json --open    :: todos os jogadores + JSON + abre o HTML
cs2coach analyze                                    :: usa a demo mais recente de demos\
cs2coach coach demos\partida.dem -p "seu nick"      :: análise + feedback do coach (Claude API)
```

| Opção | O que faz |
|---|---|
| `-p, --player` | nick (ou parte dele) ou SteamID64. Sem isso, analisa todos os 10 jogadores |
| `-o, --out` | pasta de saída (padrão `reports\`) |
| `--json` | salva também o resultado bruto em JSON |
| `--open` | abre o HTML no navegador |
| `--no-html` | não gera HTML |
| `--no-3d` | HTML sem o mapa 3D / replay (arquivo bem menor) |
| `--include-warmup` | inclui o aquecimento (padrão: ignora) |
| `--no-duels` | não calcula os duelos (eles somam ~15 s e precisam do mapa extraído do CS2; sem o mapa, o relatório sai sem eles) |
| `--cs2` | pasta `game/csgo` do CS2, se não for achada sozinha (para extrair o mapa dos duelos) |
| `-q, --quiet` | não imprime o relatório no terminal |

### Coach com a Claude API (`cs2coach coach`)
Igual ao `analyze` (mesmas opções) e, no fim, pede à Claude API um feedback de coach para **um** jogador (`-p` ou
`jogador.txt`): resumo, 3 prioridades (por que importam, os números desta partida, exercícios e os `demo_gototick`
para rever) e um plano de treino. Sai no terminal, numa seção "Coach" no topo dos detalhes do HTML e no JSON (`coach`).
- **Chave:** crie em console.anthropic.com e defina antes de rodar: `set ANTHROPIC_API_KEY=sk-ant-...` (cmd) ou
  `$env:ANTHROPIC_API_KEY="sk-ant-..."` (PowerShell). Nunca vai para arquivo. Sem ela, o relatório sai normal e o
  comando avisa e termina com erro.
- Cada chamada é cobrada na sua conta da Claude API (modelo `claude-opus-5-5`). Precisa do pacote `anthropic`
  (`setup.bat` ou `pip install -e ".[dev]"` de novo).

### Onde conseguir demos
- **Premier/Competitivo (Valve):** no CS2, *Assistir → Suas partidas → baixar*. A demo fica em
  `...\Steam\steamapps\common\Counter-Strike Global Offensive\game\csgo\replays\`.
- **FACEIT:** na sala da partida, *Watch demo / Download*. Venha compactada (`.gz`/`.zst`):
  descompacte antes (7-Zip resolve).
- **Pros (para benchmark, Fase 4):** HLTV → página da partida → *GOTV Demo* (vem em `.rar`).

### Visualizador de demo (o mapa de verdade + "Meus erros")
Dê dois cliques em **`ver.bat`** (ou arraste uma `.dem` em cima dele). Ele abre o navegador em
`http://127.0.0.1:8765` com a partida rodando no mapa 3D real, extraído do **seu** CS2.

```bat
cs2coach view demos\partida.dem -p "seu nick"   :: abre o visualizador
cs2coach view --errors                          :: já abre com o painel "Meus erros"
cs2coach map de_dust2 de_mirage                 :: só extrai mapas (cache em maps\)
cs2coach map --textures de_dust2                :: também gera o mapa com as texturas do jogo (~1–3 min, 8–32 MB)
```

- **Quem é você:** crie `jogador.txt` na pasta do projeto com seu nick ou SteamID64 na 1ª linha.
  `analisar.bat` e `ver.bat` passam a usar isso quando não houver `--player`.
- **Primeira vez em cada mapa:** o programa acha o CS2 (Steam), baixa o Source2Viewer-CLI para
  `tools\` e exporta o mapa para `maps\<mapa>.cs2map` (~1 min, 2–8 MB). Nas próximas vezes é instantâneo.
  Os 9 mapas do Active Duty foram testados (ver "Mapas testados" na Fase 1.6).
  Se não achar o CS2: `--cs2 "...\Counter-Strike Global Offensive\game\csgo"`. Sem mapa, usa a nuvem de pontos.
- **Com texturas:** `cs2coach map --textures <mapa>` gera `maps\<mapa>.cs2tex` com as texturas reais do seu CS2.
  O visualizador usa sozinho se o arquivo existir (`cs2coach view --no-textures` volta para o mapa só com cores).
  Precisa do Pillow (`setup.bat` ou `pip install -e ".[dev]"` de novo).
- **Jogadores com o modelo do CS2:** na 1ª vez, o `cs2coach view` extrai do seu CS2 os agentes padrão (SAS para CT,
  Phoenix para TR) para `maps\models\` (~6 s, ~11 MB cada), já animados: parado, andando, correndo e agachado
  nas 4 direções, com a pose de rifle, pistola ou faca conforme a arma na mão. `--no-agents` volta às cápsulas.
- **Arma na mão:** na visão do jogador aparecem os braços e a arma do CS2 (a do tick), com saque na troca, tiro em
  cada disparo e recarga quando ele aperta R. Na 1ª vez extrai os braços de cada time (~10 s) e as armas que aparecem
  na demo (~1 s cada) para `maps\models\viewmodels\`. `--no-viewmodel` desliga. A posição é a do
  `viewmodel_presetpos` do CS2: **Couch (2)** por padrão (o mais usado), Desktop (1) ou Classic (3) em Configurações → "Arma na mão".
- **Tela (CS-59, layout "Transmissão", como o HUD de espectador do CS2):** o jogo ocupa a tela inteira e tudo fica por
  cima, sem nada repetido:
  - em cima à esquerda: o mapa (com o botão de pasta para trocar de demo) e o radar embaixo;
  - em cima no meio: o placar TR × CT nas cores dos times, um tracinho por jogador (apagado = morto), relógio e
    "Round N de M"; ★ marca o seu lado;
  - em cima à direita: o cartão **Coach** com o erro ou duelo de **agora** (ou o **próximo**), "Rever", "Próximo", a
    linha do seguinte e os botões "Meus erros N" / "Meus duelos N" que abrem a lista (a lista abre no lugar do cartão
    e fecha no × ou Esc); o killfeed fica embaixo do cartão;
  - embaixo: TR à esquerda e CT à direita (a vida é o fundo da linha), e no meio um painel só com o jogador da câmera
    (vida, nome, arma, K/D, velocidade × limite e teclas);
  - a faixa de baixo tem uma linha: ⏮ ← ▶ → ⏭, a linha do tempo, o tempo, o botão **"1× · Visão"** (abre velocidade,
    câmeras, raio-X e granadas) e a engrenagem. Os botões de round saíram: o round aparece no placar e no tooltip da
    linha do tempo, e ⏮ ⏭ / `[` `]` trocam de round.
  - No celular: o seletor de jogador fica no topo, do cartão Coach só o botão "Erros", e a linha do tempo ganha uma linha própria.
- **Scope (CS-62):** na Visão, quando o jogador mira com AWP, SSG 08, G3SG1 ou SCAR-20, a tela vira a luneta do jogo
  (FOV do zoom 1/2, máscara preta redonda e as linhas finas); AUG/SG 553 mostram a luneta com ponto vermelho. Sem a
  arma na mão nem a mira normal enquanto mira; nas outras câmeras nada muda.
- **Teclas:** o teclado no painel de baixo mostra o que o jogador da câmera está apertando (W A S D, Shift, Ctrl, pulo, M1, M2, R, E).
  Demos que não gravam os botões (FACEIT) mostram as teclas **estimadas** pelo movimento, com o selo "estimado" (CS-27);
  se nem isso der, o teclado vira o aviso "Esta demo não grava as teclas".
- **Jogadores (CS-33):** as listas embaixo (TR à esquerda, CT à direita, CS-59) mostram os 10 do round atual com tecla, nome, arma,
  abates/mortes e vida. Clique numa linha ou use **1–5** (TR) / **6–0** (CT) para ver por aquele jogador;
  **Q/R** = anterior/próximo vivo; **L** mostra/esconde a lista (no celular ela começa escondida; o seletor do topo
  continua). `Tab` não foi usado de propósito: é a tecla de navegar pelos botões com o teclado.
- **Configurações (CS-34):** a engrenagem (no canto de baixo à direita, CS-59) liga/desliga lista de jogadores, nomes, traçantes, teclas, medidor
  e mira, e ajusta o campo de visão (90° = o do CS2). Fica salvo no navegador. Ali também ficam **"Copiar link deste
  momento"** (tick + jogador + câmera; abre neste PC com a mesma demo no visualizador) e a lista de atalhos (`?`).
- **Seguir e clicar (CS-35):** quando o jogador da câmera morre com a demo tocando, a câmera vai para **quem matou**
  1,5 s depois (ou para o próximo do time, ou fica: escolha em Configurações → "Quando o jogador morre"). Não troca
  no modo "Meus erros" nem ao voltar na linha do tempo. **Clique num boneco** (em qualquer câmera) para ver por ele.
- **Câmeras (CS-36):** **Visão** (olho do jogador), **3ª pessoa** (atrás do ombro, seguindo a mira; não entra na parede),
  **Órbita** (gira em volta do jogador), **Voo** (noclip: W A S D anda para onde olha, E/Q sobe/desce, Shift mais rápido,
  arrastar olha, roda do mouse muda a velocidade), **Cima** (seguindo o jogador) e **Mapa** (o mapa inteiro de cima;
  arrastar move, roda dá zoom). `C` alterna; `?cam=third|free|fly|top|map` abre direto.
- **Duelo e visão do inimigo (CS-37):** a câmera **Duelo** fica atrás e acima de você, olhando para o adversário: os
  dois no mesmo quadro. No cartão do erro, **"Ver de fora"** abre ela e **"Visão do inimigo"** (ou `V`) abre uma janela
  no canto com o que o adversário via naquele momento (Esc fecha). Adversário = quem você acertou ou, se errou, o
  inimigo vivo mais perto da sua mira (até 45°).
- **Radar (CS-38):** minimapa em cima à esquerda, embaixo do nome do mapa (tecla `M` ou Configurações): pontos por time com o traço da
  mira, X nos mortos, smokes e fogo, o jogador da câmera com anel branco; contorno mais claro = andar de cima. Clique
  num ponto para ver por aquele jogador; clique no fundo leva a câmera "Órbita" para aquele lugar.
- **Linha do tempo e rounds (CS-39):** na linha do tempo, seus abates (traço branco), suas mortes (vermelho) e a
  bomba (losango: laranja = plantada, azul = desarmada, vermelho = explodiu); passando o mouse aparece o round, o
  relógio e o que aconteceu. (Os botões de round com `2K`/morreu saíram no layout da CS-59.)
- **Abrir outra demo (CS-40):** o botão de pasta ao lado do nome do mapa (no celular: Configurações → "Abrir outra demo…") lista os
  `.dem` da pasta `demos\` e abre a escolhida sem fechar o `ver.bat` (mapa, agentes e arma são preparados de novo; se
  o mapa daquela demo ainda não foi extraído, extrai na hora). Velocidade, câmeras, raio-X e granadas ficam no botão
  **"1× · Visão"** da faixa de baixo (CS-59; antes, só no celular, no botão ⋯).
- **Controles:** Espaço = play/pausa · ← → = 5 s (Shift = 1 frame) · `[` `]` = round · `E` = próximo erro ·
  `C` alterna a câmera (Shift+C volta) · `X` raio-X · `G` granadas · Esc fecha painel/cartão.
- **Granadas:** a trajetória de cada granada aparece enquanto ela voa (branco = smoke, amarelo = flash,
  vermelho = HE, laranja = molotov/incendiária), a smoke vira uma nuvem cinza (~144 u de raio) pelo tempo
  real dela, o molotov um disco laranja no chão, e flash/HE um estouro curto. O botão "Granadas" (ou `G`) esconde tudo.
- **Meus erros:** a lista (Para rever / Imprecisos / Todos) e os pontos vermelhos na linha do tempo.
  Clicar num erro volta 2,5 s, mostra (na câmera e na velocidade em que você estiver, CS-55/CS-57), **pausa no
  tick do tiro** e abre um cartão com o que aconteceu, a velocidade × limite e um mini-gráfico.
  "Ver de fora" troca para a câmera livre para ver a cena de cima/atrás.
- **Erros e duelos de quem você está vendo (CS-54):** o painel ("Meus erros"/"Meus duelos" no ★ do `jogador.txt`;
  "Erros de <nome>"/"Duelos de <nome>" nos outros), as contagens, as marcas da linha do tempo (abates, mortes, erros,
  duelos) e o "próximo erro" seguem o jogador da câmera; trocar (lista, seletor, 1–0, Q/R, clique no boneco) refaz
  tudo. Por isso o `meta.mistakes` traz os primeiros tiros de **todos** os jogadores (com fantasma e duelo; Dust2:
  744 tiros, meta.json 1,2 MB) e o `meta.duel_summary.players` todos.
- **Meus duelos (CS-51):** botão ao lado de "Meus erros", no cartão Coach (no celular, o seletor Erros | Duelos dentro do painel).
  Resumo (duelos, % vencidos, % em que viu primeiro, % vencidos vendo primeiro × a partida) e a lista (round,
  adversário, quem viu primeiro, distância, venceu/perdeu). Clicar volta 1 s antes de os dois se verem, na **Visão**
  do jogador — ou na câmera em que você já estiver (CS-55): rever um erro ou duelo nunca troca a câmera; ela só muda pelos
  botões de baixo (e "Ver de fora"), e a Duelo fica com o adversário do erro/duelo. Na linha do tempo, uma faixa por duelo (verde = venceu, vermelho = perdeu, cinza = sem
  abate). Os duelos são calculados ao abrir (~15 s a mais) quando o mapa do CS2 existe; sem o mapa, o botão some.
- **A lista acompanha a demo (CS-56):** com o painel aberto, cada linha (erro ou duelo) fica **esmaecida** quando já
  passou, com a etiqueta **"agora"** (fundo azul) dentro da janela que o "rever" mostra (erro: 2,5 s antes do tiro até
  0,5 s depois; duelo: 1 s antes até o fim) e **"próximo"** no seguinte; o selo do round atual (R3…) fica aceso. Nas
  listas em ordem de tempo (Duelos, Imprecisos, Todos) a lista rola sozinha para deixar o "agora/próximo" a ~1/4 da
  altura; "Para rever" (ordem de gravidade) só marca. Rolar a lista à mão (roda, dedo, clique, teclado) pausa a rolagem
  automática por 4 s. O DOM só muda quando o round ou o "agora/próximo" muda (`paintListTime`, no laço de quadros).
- **Duelo no cartão e na câmera Duelo (CS-45):** quando o erro cai num duelo (`mistakes[].duel` = índice em
  `meta.duels`), o cartão ganha a frase "Ele te viu N ms antes… Você reagiu em X ms e ficou exposto Y ms… Sua mira
  estava a Z° da cabeça dele (lateral, altura)". Com um duelo em foco (duelo clicado ou erro em duelo), em qualquer
  câmera e perto do tempo do duelo (2 s antes a 3 s depois), uma barrinha no topo com as marcas "se viram" (ou "<nome>
  viu" em ticks diferentes) e "<nome> atirou" do 1º tiro de cada um, e o tick atual (CS-53).
- Pular na linha do tempo cancela a troca automática de câmera agendada (CS-35), e ela não acontece durante a revisão
  de um duelo: antes, a troca de uma morte anterior disparava depois do pulo e mudava quem é "você".
- **Fantasma do tiro certo (CS-46):** nos erros de movimento (em movimento, atirou cedo, parou devagar), o cartão diz
  "Com counter-strafe a partir de quando você viu o adversário, você estaria preciso em X ms (Y ms antes do seu
  clique). O adversário atirou em Z ms." e o mini-gráfico ganha a velocidade do fantasma (tracejada, azul) com a marca
  de quando ficaria preciso. Nas câmeras de fora, um boneco azul translúcido (o agente do time, 40%) anda pelo caminho
  simulado e para; some colado na câmera e na visão do próprio jogador. Botão "Fantasma" no cartão liga/desliga.
  `mistakes[].ghost = {t0, from, x[], y[], z, v[], ok, opp_shot}` (posição/velocidade tick a tick desde `t0`).
- O medidor de velocidade embaixo mostra a velocidade atual × o limite de precisão da arma na mão.

### O relatório 3D
O HTML abre com um **mapa 3D** da partida. O mapa é desenhado só com as posições por onde
os jogadores passaram, sem precisar de arquivos do jogo. Nele aparecem os seus primeiros tiros:

- **Cor** = situação do tiro: verde = preciso (parado/counter-strafe), amarelo = parada lenta,
  vermelho = impreciso (atirou cedo, em movimento ou no ar). **Bola grande** = acertou, **pequena** = errou.
- **Arraste** gira, **botão direito** move, **scroll** dá zoom. Filtros por situação e por round ficam no topo.
- **Clique num tiro** (ou numa linha de "Momentos para rever") para abrir o **replay** dos 2 s antes:
  trajeto colorido pela velocidade, linha de mira, inimigos vivos (a vítima em amarelo) e o
  gráfico de velocidade × limite de precisão. Teclas: **← →** navegam entre tiros e **espaço** dá play/pausa.
- O three.js vai **embutido** no HTML, então o relatório funciona offline e com duplo clique (file://).
  É preciso um navegador com WebGL (Chrome, Edge e Firefox atuais têm).

### Rever um erro no jogo
O relatório traz, para cada erro, um comando como `demo_gototick 41895`. Abra a demo
no CS2 (`playdemo replays/arquivo` ou pelo menu), abra o console e cole o comando:
ele volta **2 s antes** do tiro. Em seguida use `spec_player "nick"` para ver pela visão do jogador.

### Testes
```bat
.venv\Scripts\activate
pytest
```
`tests/test_detectors.py` e `tests/test_replay.py` usam dados sintéticos (não precisam de demo). `tests/test_demo_real.py`
roda automaticamente se houver alguma `.dem` em `demos\`.

---

## Tasks (Linear)

As tasks do projeto ficam no Linear: **https://linear.app/cs-coach-demo/team/CS/active** (time `CS`, conector Linear).

| Projeto | Conteúdo |
|---|---|
| Fase 2 — Crosshair placement e spray | CS-5, CS-6, CS-18, CS-20 |
| Fase 3 — Visibilidade, duelos e peeks | CS-7, CS-19, CS-21, CS-22 |
| Fase 4 — Sensibilidade, benchmark e ML | CS-8, CS-9, CS-23 |
| Fase 5 — Coach com IA e automação | CS-10, CS-11, CS-12 |
| Visualizador de demo | CS-13, CS-14, CS-15, CS-16, CS-24, CS-26, CS-27, CS-28, CS-29, CS-30, CS-31, CS-32, CS-33 a CS-40, CS-42, CS-43 |

Convenções (fluxo completo em **`CONTRIBUTING.md`** — siga sempre):
- **1 task = 1 branch = 1 PR = 1 merge (squash).** Nada direto na `main`.
- O PR usa o template `docs/pull_request_template.md` e precisa contar **tudo** o que foi feito.
- Antes de começar algo, procure a task no Linear (ou crie uma) e mova para **In Progress**; PR aberto → **In Review**; merge → **Done**.
- Branch com o nome sugerido pelo Linear (`gitBranchName`, ex.: `thiagocastagnazzi/cs-5-...`) e o ID (`CS-5`) na mensagem do commit.
- Cada task diz **o que**, **como**, **arquivos** e **pronto quando**. Mantenha esse formato ao criar novas.
- **Arquivos** = o que a task cria, altera e só lê. Duas tasks podem rodar ao mesmo tempo se as listas de
  "Altera" não se cruzarem (o `CLAUDE.md` não conta: cada task mexe na própria seção). Achou outro arquivo
  no meio do trabalho? Atualize a lista na task.
- Dependências usam "blocked by" do Linear (ex.: spray CS-18 depende da tabela de recoil CS-6).
- Labels: `Feature`, `Improvement`, `Bug` e **`Precisa do CS2`**.
- **`Precisa do CS2`** = a task usa arquivos do jogo (`game/csgo`: extrair mapas, ler cfg) ou os mapas
  extraídos (`maps/*.cs2map`, que não vão para o git). Sem essa etiqueta, a task roda em qualquer PC com
  Python e as demos. Num PC sem CS2, filtre por "sem a etiqueta Precisa do CS2". Para as tasks que só
  precisam dos `.cs2map`, copiar a pasta `maps/` do PC com CS2 já resolve.
- Ao criar uma task nova, marque `Precisa do CS2` sempre que ela depender disso.

---

## Arquitetura

```
 .dem ──► parsing.py ──► MatchData (DataFrames) ──► detectors/* ──► analysis.py ──► report/*
          (demoparser2)   shots, hurts, deaths,       movimento,      métricas por     terminal
                          speeds, ticks, players      acerto, ...     jogador +        HTML (+3D)
                                                                       diagnóstico     JSON
                                                          replay.py ──► scene (mapa + replays) ──┘
```

Princípios:
1. **Só `parsing.py` conhece o demoparser2.** Todo o resto recebe DataFrames normalizados.
   Se a biblioteca mudar (ou trocarmos por awpy/demoinfocs), só esse arquivo muda.
2. **Detectores são funções puras sobre DataFrames.** Cada detector adiciona colunas aos
   tiros (ou cria tabelas próprias, ex.: duelos). Isso deixa tudo testável com dados sintéticos.
3. **Limiares ficam em `config.py`; dados de armas em `weapons.py`.** Nada de número mágico
   espalhado no código.
4. **`analysis.py` produz um dicionário serializável** (o "relatório"). Terminal, HTML e JSON
   só apresentam esse dicionário. A futura API/LLM consome o mesmo JSON.
5. **Nunca ler memória do jogo nem injetar nada** (risco de VAC). As fontes são demo,
   arquivos de config e Game State Integration.

### Estrutura de pastas
```
cs2-coach/
├── CLAUDE.md               ← este arquivo
├── CONTRIBUTING.md         ← regras de task → branch → PR → merge
├── docs/pull_request_template.md
├── README.md
├── pyproject.toml          ← dependências e o comando `cs2coach`
├── requirements.txt
├── setup.bat / analisar.bat / jogadores.bat / ver.bat   ← atalhos para Windows
├── publicar.bat            ← cria/atualiza o repositório privado no GitHub (git do Windows)
├── jogador.txt             ← (opcional) seu nick ou SteamID64
├── maps/                   ← mapas extraídos do seu CS2 (.cs2map; não versionar/redistribuir)
├── tools/                  ← Source2Viewer-CLI baixado automaticamente
├── demos/                  ← coloque as .dem aqui (ignorado pelo git)
├── reports/                ← relatórios gerados (ignorado pelo git)
├── src/cs2coach/
│   ├── cli.py              ← comandos `players`, `analyze`, `view` e `map`
│   ├── config.py           ← limiares (AnalysisConfig) e TICK_RATE
│   ├── weapons.py          ← velocidade máxima e categoria de cada arma
│   ├── parsing.py          ← .dem → MatchData
│   ├── keys_estimate.py    ← teclas estimadas pelo movimento quando a demo não grava `buttons` (CS-27)
│   ├── analysis.py         ← orquestra detectores, métricas, diagnóstico
│   ├── replay.py           ← dados do mapa 3D e do replay do relatório (binário compacto)
│   ├── mapgeo.py           ← extrai o mapa do CS2 (Source2Viewer) → maps/<mapa>.cs2map
│   ├── visibility.py       ← linha de visão: BVH dos triângulos do .cs2map + smoke (Fase 3)
│   ├── coach.py            ← feedback de coach com a Claude API (Fase 5)
│   ├── ghost.py            ← fantasma do counter-strafe: simula a parada (física do Source)
│   ├── maptex.py           ← mapa com texturas (opcional) → maps/<mapa>.cs2tex
│   ├── models.py           ← agentes do CS2 (glb enxuto com animações) → maps/models/<agente>.glb;
│   │                         braços + armas de 1ª pessoa → maps/models/viewmodels/
│   ├── playback.py         ← partida inteira em frames (todos os jogadores) para o visualizador
│   ├── viewer.py           ← servidor local (127.0.0.1) do visualizador
│   ├── viewer_static/      ← index.html + app.js do visualizador (three.js)
│   ├── detectors/
│   │   ├── movement.py     ← movimento no tiro / counter-strafe / rajadas
│   │   ├── accuracy.py     ← liga tiro → dano; morreu logo depois?
│   │   └── duels.py        ← tabela de duelos (linha de visão entre inimigos)
│   └── report/
│       ├── terminal.py     ← saída no terminal (rich)
│       ├── html.py         ← HTML (jinja2) e JSON
│       ├── templates/report.html  ← página + visualizador three.js
│       └── vendor/         ← three.js r170 + OrbitControls (MIT), embutidos no HTML
├── skills-threejs/         ← skills de three.js (cloudai-x/threejs-skills); mova para .claude/skills/
├── skills-design/          ← skills de design/animação (emilkowalski/skills); mova para .claude/skills/
└── tests/
```

### Modelo de dados (`MatchData`)

| Tabela | Uma linha por | Colunas principais |
|---|---|---|
| `shots` | tiro de arma de fogo | `tick, round, player, name, team, weapon, scoped, airborne, ducking, speed` |
| `hurts` | dano de arma de fogo | `tick, attacker, victim, weapon, hitgroup, dmg_health` |
| `deaths` | morte | `tick, victim, attacker, weapon, headshot` |
| `speeds` | jogador × tick | `tick, player, speed` (velocidade horizontal, u/s) |
| `ticks` | jogador × tick | `tick, player, X, Y, Z, pitch, yaw, speed, alive, team, health, duck, weapon, keys, zoom` |
| `rounds` | round | `round, start (fim do freeze), end, winner (2=T, 3=CT, 0=?)` |
| `players` | jogador | `player, name, team, shots` |
| `grenades` | lançamento | `id, type (smoke/flash/he/molotov/decoy), player, team, start, end` (end = pousou/estourou) |
| `grenade_paths` | lançamento × tick | `id, tick, X, Y, Z` (de `start` a `end`) |
| `effects` | smoke/fogo/estouro | `type (smoke/fire/flash/he), start, end, X, Y, Z, player` (flash/he: start = end) |
| `bombs` | evento da bomba | `tick, type (planted/defused/exploded), player` |

- `player` = SteamID64 em texto (bots viram `BOT:<nick>`).
- `team`: 2 = T, 3 = CT.
- `round` começa em 1. Aquecimento é removido por padrão.
- `zoom` (int8, CS-62) = 0 sem mirar, 1/2 = nível da luneta (`is_scoped` + `zoom_lvl` do `parse_ticks`; AUG/SG 553 não
  têm `zoom_lvl` → 1). Na Dust2: 3665 ticks de AWP e 1058 de SSG 08 com zoom (amostra a cada 4 ticks).
- `keys` (uint16) = teclas apertadas no tick, um bit por tecla na ordem de `parsing.KEY_NAMES`
  (W, A, S, D, JUMP, DUCK, WALK, FIRE, M2, RELOAD, USE). Vem de `buttons` quando a demo grava; senão é **estimada**
  (`keys_estimate.py`, CS-27: só W A S D, pulo, Ctrl, Shift e M1). A origem fica em `MatchData.meta["keys_source"]`
  (`"demo"` | `"estimado"`) e vai para o `meta.json` como `keys_source`.

Depois dos detectores, `shots` ganha: `burst_id, first_shot, bullet_in_burst, max_speed,
accurate_speed, speed_ratio, category, stop_ticks, wait_ticks, hit, headshot_hit, damage, died_after`.

**Duelos** (`analysis.build_match_duels`, só com o `.cs2map`): um por linha, `round, start, end, a, b, first_seen_by,
winner, a_first_shot_tick, b_first_shot_tick, distance, a_angle, b_angle` (`a < b`; `first_seen_by`/`winner` = chave do
jogador ou ""; ângulos = graus entre a mira e o outro no início) e, da CS-45, `a_saw_tick, b_saw_tick` (quando cada um
viu o outro), `a_reaction_ms, b_reaction_ms` (viu → 1º tiro), `a_exposed_ms, b_exposed_ms` (o outro viu → 1º tiro;
negativo = atirou antes de ser visto), `a_aim_yaw_deg, a_aim_pitch_deg, b_aim_yaw_deg, b_aim_pitch_deg` (mira até a
cabeça do outro no tick em que viu; pitch positivo = mira abaixo). NaN quando não houver. O relatório leva o resumo em `report["duels"]`
(partida) e `players[i]["duels"]` (`duels, won, lost, win_pct, seen_first_pct, win_pct_seen_first`); `None` sem o mapa.

### Fatos sobre demos de CS2 (verificados com o demoparser2 0.42)
- Gravadas a **64 ticks/s** (1 tick ≈ 15,6 ms). O subtick não aparece com resolução total.
- `player_hurt` sai **no mesmo tick** do `weapon_fire` que o causou, então o vínculo tiro→dano é exato.
- `velocity_X/Y` nos eventos e no `parse_ticks` são idênticos (velocidade real, não derivada).
- `is_airborne`, `is_scoped`, `ducking`, `team_num`, `pitch`, `yaw` e `aim_punch_angle` estão disponíveis por tick.
- `parse_ticks` da partida inteira é rápido: ~2,5 s / 1,5 milhão de linhas numa demo de 270 MB (24 rounds).
- Use **`parse_events` (plural)** para vários eventos: cada `parse_event` relê a demo inteira (3 chamadas = 6 s → 1 chamada = 3,8 s).
- **Granadas (`parse_grenades`, ~0,6 s):** uma linha por tick × entidade, inclusive a granada **na mão** (classe
  `CSmokeGrenade`, sem posição). Só as classes `*Projectile` têm trajetória; molotov e incendiária são ambas
  `CMolotovProjectile`. O `grenade_entity_id` é **reutilizado** na partida (79 reusos em 386 lançamentos na Dust2):
  buraco de > 1 tick = lançamento novo. A smoke continua parada no chão enquanto a fumaça dura; o último tick em
  que o projétil se move fica 1–15 ticks antes do `smokegrenade_detonate`. O flash some 1 tick antes do `flashbang_detonate`.
- `entityid` dos eventos de granada = id do projétil (smoke/flash/HE/decoy); no `inferno_*` é o id do fogo, que
  casa `startburn` → `expire`. Duração medida: smoke 1411 ticks (~22 s com o fade), fogo até 449 ticks (~7 s).
  Os ids também se repetem nos eventos: um `_expired` só vale dentro da duração normal. Sem evento de fim, a
  smoke/fogo some no `round_start` seguinte.
- Num tiro que mata, a vítima já aparece `is_alive=False` **no próprio tick** do tiro. Use o tick anterior para saber quem estava vivo.
- Steamids vêm como **string** nos eventos e como **uint64** no `parse_ticks`. `parsing.py` normaliza.
- **`approximate_spotted_by`** (`parse_ticks`) = lista de steamids de quem está vendo aquele jogador. É atrasado
  (até ~32 ticks antes/depois da linha de visão real), a smoke bloqueia, e o campo de visão de quem vê não conta
  (filtrar por FOV de 90–180° quase não muda nada). `spotted` = alguém do outro time está vendo.
- `ducking` não vem em todas as demos; use **`duck_amount`** (0..1). Olho = Z + 64 − 18·duck.
- **`buttons`** (u64 no `parse_ticks`) = teclas apertadas no tick. Bits (`BUTTONMAP` do demoparser2): FIRE 1<<0,
  JUMP 1<<1, DUCK 1<<2, W 1<<3, S 1<<4, USE 1<<5, A 1<<9, D 1<<10, M2 1<<11, RELOAD 1<<13, **Shift (andar) 1<<16**
  (o demoparser chama de `WALK`; é o `IN_SPEED`), TAB 1<<33. Conferido na Mirage: W → velocidade para frente,
  A → para a esquerda, Shift → ~70 u/s; em 13/13 tiros imprecisos havia W/A/S/D apertado no clique e em 9/11
  counter-strafes aparecem A **e** D nos 300 ms antes do tiro. Jogador morto aparece com lixo (ex.: JUMP): filtre `alive`.
  Vem `float64` quando há NaN — `parsing.buttons_to_keys` trata.
- **Demos da FACEIT não gravam `buttons`** (Dust2, patch 14190): a coluna nem vem no `parse_ticks`; o único campo de
  botão é `m_nToggleButtonDownMask`, sempre 0. Elas trazem `CCSPlayer_MovementServices.m_bDesiresDuck` e
  `m_nLastActualJumpPressTick` (a demo de MM da Mirage só traz o primeiro). `m_bDesiresDuck` bate **100%** com o DUCK
  de `buttons` na Mirage. `m_nLastActualJumpPressTick` está numa base de tempo própria (~2,4× o tick da demo): só a
  **mudança** do valor indica o aperto. O bit JUMP de `buttons` **não** registra pulo pela roda do mouse: na Mirage
  há 146 apertos de J e 710 pulos de verdade (velocidade vertical saltando para > 200 u/s); 95% dos apertos de J viram pulo.
  `m_flMaxspeed` do movement services vale sempre 260 (não muda com a arma).
- Bomba (`bomb_planted/defused/exploded`): o campo `site` é o **índice da entidade** do bombsite (Mirage: 184/185),
  não "A"/"B". Na Mirage de teste: 7 plantas, 1 desarme, 2 explosões.
- `round_end.total_rounds_played` é contado **diferente** entre versões de demo, e o aquecimento pode ter
  vários reinícios. `parsing._rounds` usa o **último** `round_freeze_end` de cada round como início e o
  primeiro `round_end` depois dele como fim. `winner` pode vir `2/3` ou `"T"/"CT"`.

---

## Fase 1: como funciona

### Rajadas e "primeiro tiro"
Tiros do mesmo jogador com a mesma arma e intervalo ≤ `burst_gap_ticks` (20 ticks ≈ 310 ms)
formam uma rajada. O **primeiro tiro da rajada** é o que mais mede mecânica (movimento,
timing, mira). Os tiros seguintes são assunto do spray (Fase 2).

### Classificação do movimento (`detectors/movement.py`)
Para cada tiro olhamos os últimos `lookback_ticks` (40 ≈ 625 ms) de velocidade:

- `thr` = `accurate_speed_ratio` × velocidade máx. da arma (34%, ex.: AK 215 → 73 u/s)
- `fast` = `fast_speed_ratio` × velocidade máx. (75%, "estava correndo")

| Categoria | Regra | Leitura |
|---|---|---|
| `NO_AR` | `is_airborne` no tiro | erro |
| `EM_MOVIMENTO` | velocidade > thr, e não estava desacelerando de uma corrida | erro |
| `ATIROU_CEDO` | thr < velocidade < fast, vinha correndo e está desacelerando | erro de timing |
| `PAROU_DEVAGAR` | vinha correndo e chegou a thr em > `counter_strafe_max_ticks` (6) | sem counter-strafe |
| `COUNTER_STRAFE` | vinha correndo e chegou a thr em ≤ 6 ticks | ✔ |
| `PARADO` | não correu na janela e atirou abaixo de thr | ✔ |

- `stop_ticks` = do último tick "correndo" ao primeiro tick "preciso".
- `wait_ticks` = do primeiro tick preciso até o tiro.

**Calibração:** na demo de teste (MM, Mirage), o tempo de parada dos primeiros tiros tem
moda em **4 ticks (~62 ms)**, que é o counter-strafe. Paradas "soltando a tecla" ficam em
7 a 12 ticks (~110–190 ms). Por isso o corte é 6.

### Acerto (`detectors/accuracy.py`)
- `hit`: houve `player_hurt` do atirador no mesmo tick.
- `died_after`: o atirador morreu até 128 ticks (2 s) depois. Usado para priorizar os "momentos para rever".

### Métricas por jogador (`analysis.player_stats`)
- Distribuição das categorias nos primeiros tiros (você vs lobby)
- Acerto do 1º tiro: geral, **parado** e **em movimento** (a comparação mais convincente)
- Taxa de counter-strafe = `COUNTER_STRAFE / (COUNTER_STRAFE + PAROU_DEVAGAR)`
- Tempo mediano de parada (ms) e tempo entre ficar preciso e atirar
- Quebra por arma e os 10 piores momentos, com `demo_gototick`

### Diagnóstico (regras atuais)
| Regra | Atenção | Crítico |
|---|---|---|
| 1º tiro impreciso por movimento | ≥ 15% | ≥ 30% |
| Atirou antes de parar | ≥ 8% | ≥ 15% |
| Taxa de counter-strafe (≥ 5 amostras) | < 75% | < 50% |
| Tiros no ar | ≥ 3% | — |

Com menos de `min_samples` (8) primeiros tiros, o relatório só avisa que a amostra é pequena.

### Limitações conhecidas
- **Nem todo tiro é um duelo.** Spam em smoke, prefire e wallbang entram como "primeiro tiro".
  Isso derruba o % de acerto absoluto. A comparação **parado vs. em movimento** e **você vs. lobby**
  continua válida. A Fase 3 (visibilidade) vai filtrar só os tiros com inimigo à vista.
- 64 ticks: diferenças de 1 tick (~16 ms) estão no limite da precisão.
- `ATIROU_CEDO` não distingue "clicou cedo" de "decidiu atirar andando devagar de propósito" (ex.: run-and-gun de SMG em curta distância). Futuro: ponderar por arma e distância.
- Velocidades máximas em `weapons.py` são aproximadas. Confira após patches grandes.

---

## Fase 1.5: visualização 3D (como funciona)

**Python (`replay.py`)** gera a chave `scene` do relatório (só no HTML; o JSON não leva):
- **Mapa:** posições de jogadores vivos agrupadas em voxels de 16 u → nuvem de pontos
  (~35 mil pontos na Dust2). Cada voxel: `[x, y, z, densidade]`.
- **Tiros:** metadados de cada primeiro tiro (`shot_fields`) + um registro binário de tamanho fixo
  (`RECORD_LEN` int16) com:
  - trilha do atirador: ticks −128…+16 a cada 2 → `[X, Y, Z, yaw×100, pitch×100]`
  - velocidade: ticks −48…+8 a cada 1 (gráfico)
  - até 5 inimigos vivos (mais perto primeiro; a vítima sempre entra): ticks −128…+16 a cada 4 → `[X, Y, Z]`
  - ausente/morto = −32768
- Os blocos vão comprimidos com zlib + base64. O navegador abre com `DecompressionStream('deflate')`.
  Relatório de 1 jogador ≈ 1,3 MB; de 10 jogadores ≈ 2 MB (three.js embutido incluso).

**Navegador (`templates/report.html`, módulo ES):**
- Coordenadas: CS (X, Y, Z-cima) → three (x = X, y = Z, z = −Y), escala 1/100.
- Mapa = `THREE.Points` com cor por altura. Tiros = `InstancedMesh` (um draw call). Replay = cápsulas
  (atirador/inimigos), "migalhas" da trilha (`InstancedMesh`), linha de mira a partir de yaw/pitch.
- Câmera: `OrbitControls` + voo suave (`flyTo`) até o tiro selecionado.
- Gráfico de velocidade em SVG com crosshair/tooltip e playhead sincronizado com o replay.
- **Por que three.js embutido (data: URL no importmap)?** Chrome bloqueia módulos ES carregados de
  arquivos locais (file://), e CDN exigiria internet. Para atualizar a versão, ver `report/vendor/README.txt`.

**Skills:** as skills de three.js de [cloudai-x/threejs-skills](https://github.com/cloudai-x/threejs-skills)
(MIT) estão em `skills-threejs/` (fundamentals, geometry, materials, lighting, textures,
animation, loaders, shaders, postprocessing, interaction). Para o Claude Code carregá-las sozinho,
mova as 10 pastas para `.claude/skills/` na raiz do projeto (o Claude não pode escrever em `.claude`
remotamente, por segurança). **Consulte-as antes de alterar o código three.js.**

### Design do relatório (regras fixas)
Baseado nas skills de Emil Kowalski em `skills-design/` (emil-design-eng, animate, apple-design,
mobile-native, break-ui, review-animations). **Leia `emil-design-eng` antes de mexer na interface.**

- **Hierarquia:** veredito primeiro (nome, diagnóstico principal, 4 métricas com delta vs lobby),
  depois o mapa 3D com painel de tiros, depois os detalhes. O dado mais importante é o mais visível.
- **Superfícies:** sombras semitransparentes (`--shadow-card`), não bordas sólidas. Barra superior e
  painel são material translúcido (`backdrop-filter`) com fallback para `prefers-reduced-transparency`.
- **Movimento:** só `transform`/`opacity`; curvas `--ease-out` `cubic-bezier(0.23,1,0.32,1)` e
  `--ease-in-out` `cubic-bezier(0.77,0,0.175,1)`; UI ≤ 300 ms; botões `scale(0.97)` no `:active` (160 ms).
  Entrada da página escalonada (50 ms). Troca lista↔detalhe do painel: 200 ms com 10 px de deslocamento.
  Voo da câmera 520 ms (`ease-in-out`).
- **Nunca animar ação de teclado:** ← → Esc trocam de tiro/vista e reposicionam a câmera instantaneamente.
- **`prefers-reduced-motion`:** só fades, câmera sem voo, replay não toca sozinho.
- **Hover só com mouse** (`@media (hover: hover) and (pointer: fine)`); toque sem flash
  (`-webkit-tap-highlight-color`), `touch-action: manipulation`, select com 16 px no toque (sem zoom no iOS).
- **Dados reais quebram UI:** nicks longos/cirílicos/emoji, 0 tiros, 1 tiro. O nome é cortado em 2 linhas
  com `title`; listas usam `min-width: 0` + reticências; plural correto ("1 primeiro tiro").
- Ícones são SVG próprios (sprite no topo do HTML), nada de emoji como ícone.

---

## Fase 1.6: visualizador de demo (como funciona)

Inspirado no Memorin (memorin.app/lab/demos), mas **sem usar nenhum arquivo deles**: o mapa vem
do CS2 instalado no PC do usuário e o resto é nosso.

**Mapa (`mapgeo.py`)**
1. `find_cs2_csgo_dir`: `--cs2` → `CS2_PATH` → Steam (`libraryfolders.vdf`).
2. `ensure_vrf`: baixa `cli-<plataforma>.zip` do ValveResourceFormat (versão fixada em `VRF_VERSION`).
3. `export_glb`: `Source2Viewer-CLI -i maps/<mapa>.vpk --vpk_filepath maps/<mapa>.vmap_c --gltf_export_format glb --game gameinfo.gi -d`
   — **só geometria**, o caminho leve e padrão. O mapa com texturas é opcional e fica em `maptex.py` (abaixo).
4. `bake`: aplica matrizes dos nós; **eixos: glTF (x, y, z) em metros → CS (z, x, y) / 0,0254**
   (conferido: 97% das posições reais dos jogadores caem sobre um piso; outras orientações dão 19–58%);
   descarta `SKIP` (blocklight, overlays, fios, cartões de poeira/vapor/luz/brilho, metrô fora do mapa);
   simplifica com *vertex clustering* (célula de 6 u; **vegetação com célula 2×**, `VEG_CELL_MULT`) e, se
   passar de `MAX_TRIANGLES` (1,6 M ≈ 9,5 MB), refaz com célula 25% maior até 2× (só o Ancient precisou: 9,4 u);
   cor por palavra-chave do nome da malha (`PALETTE`, primeira que casar ganha; palavras curtas como
   "fern"/"tree" só valem inteiras, senão "inferno" e "streetlight" viram planta).
   O clustering usa chaves 1D `int64` (antes `np.unique(axis=0)`, que ordenava linhas como `void` e levava
   ~80% do tempo): resultado idêntico byte a byte. Só o `bake`: Inferno 417 → 68 s, Anubis 407 → 65 s,
   Ancient 285 → 135 s (3 passadas por causa do orçamento), Vertigo 24 → 4 s.
5. Formato `.cs2map` (zlib): `[u32 tamanho][header JSON][int16 xyz][u8 cor][u32 índices]`.
   O header guarda a `palette` e a `cell` usadas, então mapas antigos continuam abrindo com as cores deles.

**Mapa com texturas (`maptex.py`, CS-14, opcional)**
- Exporta com `--gltf_export_materials`. **Fato verificado:** no VRF 20.0 os shaders do CS2 (VCS v72) não são
  lidos, então ~3,6 mil avisos "Only VCS file versions 59 through 71" saem para rugosidade/AO/normal/tint, **mas
  a textura de cor sai mesmo assim**: na Dust2, 714 de 715 materiais têm `baseColorTexture` (99,99% dos
  triângulos), com o tint em `baseColorFactor` e `alphaMode` MASK (folhas) / BLEND. (A nota antiga de que
  "estoura a memória" era da VM; aqui leva 12 s e ~1,3 GB de glb+PNG num diretório temporário.)
- Simplificação: o mesmo clustering de 6 u, mas a chave inclui a **UV em degraus de 1/16** (`UV_STEP`) para não
  juntar vértices através de costura de UV; orçamento `MAX_TEX_TRIANGLES` = 2 M (célula sobe até 2×).
- Texturas reduzidas a 512 px (`TEX_SIZE`) em WebP q80; alpha só onde o material não é OPAQUE; imagens
  repetidas entram uma vez.
- Formato `.cs2tex`: `b"CS2T"` + u32 + header JSON (materiais com `image`, `color`, `alpha`, `cutoff`,
  `start`/`count` em triângulos; imagens com `offset`/`length`) + geometria zlib (int16 xyz, float32 uv,
  u32 índices, por material) + WebP. Formato próprio em vez de glTF/`GLTFLoader`: mesmo caminho do `.cs2map`,
  nada novo em `vendor/` e controle do tamanho.
- Navegador: `createImageBitmap` + `THREE.Texture` com `flipY = false` (UV no padrão glTF), `RepeatWrapping`,
  `SRGBColorSpace`, anisotropia 8; um `MeshLambertMaterial` por grupo (`flatShading`, `alphaTest` no MASK,
  `transparent` no BLEND). Mesma luz do mapa sem textura.

| Mapa | Triângulos | Célula | Texturas | Tamanho |
|---|---|---|---|---|
| Dust2 | 1,63 M | 6 u | 227 | 20,1 MB |
| Mirage | 603 k | 6 u | 270 | 13,0 MB |
| Inferno | 2,28 M | 11,7 u | 240 | 27,9 MB |
| Nuke | 1,12 M | 6 u | 199 | 12,0 MB |
| Ancient | 3,13 M | 11,7 u | 97 | 32,3 MB |
| Anubis | 1,75 M | 6 u | 199 | 20,1 MB |
| Train | 1,96 M | 7,5 u | 233 | 25,1 MB |
| Overpass | 1,60 M | 6 u | 301 | 22,8 MB |
| Vertigo | 847 k | 6 u | 155 | 8,5 MB |

`cs2coach map --textures` nos 8 mapas além da Dust2: 23 min 40 s (Ancient e Inferno são os lentos: 3 passadas
pelo orçamento). Ancient fica acima de 2 M triângulos mesmo com célula 2×; o orçamento só sobe a célula até 2×.

**Mapas testados (CS-15, CS2 de out/2026, VRF 20.0)** — `cs2coach map <9 mapas> --force` = 7 min 50 s no total:

| Mapa | Triângulos (entrada → saída) | Célula | Tamanho | Spawns com piso ≤ 40 u / ≤ 80 u |
|---|---|---|---|---|
| Dust2 | 4,10 M → 1,03 M | 6 u | 5,5 MB | 90% / 100% (demo real: 92,9% das posições até 16 u, igual à `main`) |
| Mirage | 1,27 M → 310 k | 6 u | 1,9 MB | 97% / 100% |
| Inferno | 8,61 M → 1,42 M | 6 u | 8,2 MB | 92,5% / 97,5% (1 spawn fora da área jogável) |
| Nuke | 3,21 M → 567 k | 6 u | 3,2 MB | 100% / 100% |
| Ancient | 9,17 M → 1,31 M | 9,4 u | 7,9 MB | 100% / 100% |
| Anubis | 3,43 M → 1,24 M | 6 u | 7,0 MB | 100% / 100% |
| Train | 8,11 M → 1,25 M | 6 u | 6,7 MB | 100% / 100% |
| Overpass | 3,67 M → 805 k | 6 u | 5,0 MB | 100% / 100% |
| Vertigo | 1,98 M → 377 k | 6 u | 2,0 MB | 100% / 100% |

- **Como conferir os eixos sem demo:** os spawns (`info_player_terrorist/counterterrorist`) saem do entity lump
  do próprio mapa (`Source2Viewer-CLI -i maps/<mapa>.vpk -f maps/<mapa>/entities/default_ents.vents_c -d`).
  Conta-se quantos têm um triângulo de piso (normal para cima) logo abaixo. Com os eixos trocados/espelhados
  em torno da origem (−X, −Y, X↔Y…), o melhor caso cai para 0–90% (Nuke −Y: 90%, por ser cheio de pisos
  grandes empilhados); a orientação certa é sempre a maior. Spawns que só acham piso entre 40 e 80 u ficam no alto de escadas.
- **Radar oficial:** `pak01_dir.vpk` tem `resource/overviews/<mapa>.txt` (`pos_x`, `pos_y`, `scale` do radar
  1024 px) e `panorama/images/overheadmaps/<mapa>_radar_psd.vtex_c`. Serve para alinhar coisas ao radar no futuro;
  para conferir eixos não discrimina bem (telhados e terreno fora da área jogável também são "piso").
- **Água:** Nuke (canal), Anubis (mar/canal) e Ancient (lagos) saem com malha de água (`#4d7a88`). A água do
  canal da Overpass **não** vem no glb (não há malha com esse nome), então lá aparece o fundo do canal.
- Vertigo: o prédio inteiro vem junto (Z de −992 a 17 798 com o guindaste); a área jogável fica no topo.

**Partida (`playback.py`)**: frames a cada 2 ticks (32 Hz) × jogadores × 10 campos int16
(`x, y, z, yaw·100, pitch·100, speed, hp, flags, weapon, keys`); `flags` = vivo | CT<<1 | duck(0..15)<<2 | zoom(0..2)<<6;
`keys` = **OR dos 2 ticks** do frame (um toque de 1 tick no counter-strafe não some).
Cada erro leva `keys` tick a tick dos 48 ticks antes do tiro (`KEYS_WINDOW`, 750 ms, a janela do mini-gráfico).
Dust2 24 rounds = 3,1 MB comprimido. `meta.json` traz rounds, kills, tiros, erros (todos os primeiros
tiros dos jogadores analisados, com categoria/severidade/velocidade/limite) e velocidade máx. por arma.
**Granadas (CS-13):** `meta.grenades` = `{type, p, team, t0, t1, path}` com `path` = `[x, y, z, …]` a cada 2 ticks
a partir de `t0` e o último ponto exatamente em `t1`; `meta.effects` = `{type, t0, t1, x, y, z, p}`.
Dust2 24 rounds: 386 lançamentos + 382 efeitos ≈ 470 KB a mais no JSON (sem compressão; é localhost).

**Servidor (`viewer.py`)**: `ThreadingHTTPServer` só em 127.0.0.1 (porta 8765 ou a próxima livre).
Rotas: `/` (index.html), `/static/*`, `/vendor/*` (three.js), `/api/meta.json`, `/api/frames.bin`,
`/api/map.bin` (ou `/api/cloud.json`). ES modules funcionam porque é http (não file://).
**Trocar de demo (CS-40):** `GET /api/demos` (nome, MB, data, qual está aberta), `POST /api/open {"name"}` e
`GET /api/status` (`ready`/`loading`/`error` + passo atual). `safe_demo_path` só aceita um `.dem` **direto dentro** de
`demos\` (sem `/`, `\`, `..`, nome com ponto no começo ou link para fora). O POST recusa `Origin` que não seja a
própria página (outro site aberto no navegador não troca a demo). A preparação roda numa thread com o mesmo
`cli._prepare_view` da abertura e troca o dicionário de arquivos de uma vez; o navegador acompanha o status e
recarrega. `make_server` cria o servidor sem rodar (usado nos testes).

**Navegador (`viewer_static/app.js`)**
- Mapa: `MeshLambertMaterial` com `flatShading` + cor por vértice, céu/névoa claros, sol + hemisfério.
- Jogadores: **agentes do CS2** (CS-29, abaixo) com rótulo HTML de nome e HP; sem os modelos, cápsula com
  "nariz" indicando para onde olha e cor do time.
- **Agentes (CS-29, `models.py` + `app.js`):**
  - Extração: `agents/models/<agente>/<agente>.vmdl_c` de `pak01_dir.vpk` com `--gltf_export_materials
    --gltf_export_animations --gltf_animation_list <42 nomes>` (o agente completo tem 2.091 animações e 1,1 GB;
    com a lista: 2,7 s e 12 MB). O glb traz também braços de 1ª pessoa (`firstperson_*`), defuse kit e esqueletos
    vazios de cada arma (`animation/skeletons/weapons/*.empty_mesh_reference`).
  - `compact_glb` deixa só `thirdperson_body` + `thirdperson_default_gloves` (SAS 16,5 k / Phoenix 17,7 k
    triângulos), só a textura de cor (≤ 1024 px, JPEG embutido), sem `TANGENT`/UVs extras, e tira a **translação**
    do `root_motion`. **A rotação do `root_motion` tem de ficar**: é um quaternion constante
    `[-0,5, -0,5, -0,5, 0,5]` que converte o Z-cima das animações para o Y-cima do glTF (sem ele o agente deita).
  - Eixos: o modelo está em metros, Y para cima, olhando para +Z e com a esquerda em +X (conferido pela posição dos
    olhos e das mãos na pose parada). Na cena: escala 1/(0,0254·100) e +90° em Y, o mesmo mapeamento do mapa.
  - Animação: um `AnimationMixer` por clone (`SkeletonUtils.clone`, 2 por jogador porque o lado troca no intervalo);
    pesos = parado ↔ movimento (0–40 u/s), direções n/s/e/w pela velocidade no referencial da mira (posição de
    4 ticks antes), andar ↔ correr entre 120 e 210 u/s, `crouch_*` com `duck > 0,5`; `timeScale` = velocidade /
    velocidade do clipe (correr 230, andar 120, agachado 75). O relógio da animação anda com o tick da demo
    (pausado = parado). Mira para cima/baixo: `spine_2`, `spine_3` e `neck_0` giram −pitch/3 cada em torno do
    eixo "direita" do jogador. **A mira parte sempre da pose do clipe guardada em `userData.clipPose` (CS-42):** o
    `PropertyMixer` do three.js só regrava um osso quando o valor do clipe muda; parado ou pausado ele não regravava
    a coluna e a mira se somava frame a frame (o tronco girava sem parar). Materiais clonados por jogador (raio-X e
    destaque do jogador da câmera).
  - Qual agente: o pawn tem `CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_hModel` (handle de 64 bits). Na demo de
    teste é um valor por time (todos os TR iguais, todos os CT iguais) e não bate com MurmurHash2/64 do caminho
    do modelo; por isso o agente é o padrão de cada time. `CCSPlayerPawn.m_iItemDefinitionIndex` (5030–5034) é a luva.
- Câmeras: visão do jogador (olho, yaw/pitch, FOV 74° vertical ≈ 90° do CS em 4:3), livre (OrbitControls), de cima.
- Traçantes: linha do olho na direção da mira nos 6 ticks após cada tiro (amarelo = jogador analisado). **Param onde o
  tiro parou (CS-60):** `meta.shots` = `[tick, atirador, vítima]` (vítima do `player_hurt` do mesmo tick, −1 sem dano);
  com vítima, o traçante vai até o peito dela (projeção no raio, posição do tick anterior); sem vítima, até a primeira
  parede (raio na BVH do mapa, `tracerLen`, guardado por tiro). A BVH agora é montada ao abrir, sem aviso, e serve também
  à 3ª pessoa. O material usa profundidade: antes era `depthTest: false` com 3000 u fixos, e tiros do outro lado do
  mapa apareciam através das paredes. Dust2, rounds 3–6: 409 traçantes, nenhum chega a 3000 u, mediana 645 u.
- **Traçantes visíveis e marcas de impacto (CS-61):** `meta.shots` = `[tick, atirador, vítima, cabeça]` (`hitgroup`
  "head" do `player_hurt`). O traçante é um quad por tiro (`InstancedBufferGeometry` + `ShaderMaterial`): o vertex
  shader projeta as duas pontas, recorta no plano near e abre a faixa na tela (7 px CSS × pixel ratio, `uRes`/`uWidth`
  no `resize`); núcleo claro + brilho, mais forte perto do impacto; dura 16 ticks (`TR_LIFE`) e começa 30 u à frente
  e um pouco à direita/abaixo do olho (a arma). Cor: jogador da câmera amarelo, os outros na cor do time. Impactos =
  `THREE.Points` com tamanho fixo em px e forma no fragment shader: parede = ponto claro com contorno (2 s, rente à
  parede), corpo = X laranja, cabeça = X vermelho com anel (1,5 s, 25 u na frente da vítima, aparecem maiores e
  encolhem). `shotGeom(i)` guarda início, fim, ponto e tipo de cada tiro. "Traçantes dos tiros" liga/desliga os dois.
  **Seu tiro na parede (CS-63):** os tiros do jogador da câmera que pararam no mapa viram uma bolinha **vermelha** de
  12 px por 4 s (`IMP_MINE` = 256 ticks, tipo 4); dos outros, o ponto claro de 2 s; acerto em jogador, o X.
- Placar "VOCÊ × ELES" calculado pelo lado do jogador em cada round; relógio 1:55; kill feed de 5 s.
- Modo erros: `playMistake` volta 160 ticks e toca na velocidade escolhida; pausa no tick do
  tiro e mostra o cartão. **A velocidade só muda pelos botões 0,25×…4× (CS-57)**: rever erro/duelo e fechar o
  cartão não mexem nela (antes forçavam 0,5×/1× e caíam para 0,25× nos últimos 40 ticks), igual à câmera (CS-55). Teclado (E, ←/→) troca sem animação; mouse anima a câmera (450 ms).
- **Teclas (CS-24):** overlay de teclado (W A S D, Shift, Ctrl, Espaço, M1, M2, R, E) do jogador da câmera, no painel
  do jogador embaixo no meio (CS-59; no celular, ao lado do medidor, e some com o cartão aberto). Acende sem transição
  (é dado do tick). O cartão do erro ganha faixas tick a tick das teclas alinhadas ao mini-gráfico de velocidade
  (A/D em azul = counter-strafe visível) e a frase "No clique você ainda segurava D".
- **Teclas estimadas (CS-27, `keys_estimate.py`):** sem `buttons`, `parsing._ticks_keys` monta as teclas pelo
  movimento. Física do chão do CS2 a 64 ticks: atrito tira `max(v, 80)·5,2/64` por tick (sv_stopspeed 80,
  sv_friction 5,2) e a tecla acelera até ~20 u/s por tick na direção dela (inclusive na velocidade máxima, onde só
  repõe o atrito). Resíduo = velocidade agora − (anterior só com atrito), projetado na frente/lado da mira: > 5 u/s =
  W/A, < −5 = S/D (`KEY_THRESHOLD`); frear mais rápido que o atrito vira a tecla oposta, então o counter-strafe sai
  sozinho. Só no chão (no ar a aceleração é pequena demais). Ctrl = `m_bDesiresDuck` (sem a prop: `duck > 0,5`);
  pulo = mudança de `m_nLastActualJumpPressTick` (sem a prop: vz sobe para > 200 u/s); Shift = no chão, sem agachar,
  velocidade estável (±3 u/s) entre 42% e 58% da máxima da arma; M1 = ticks do `weapon_fire` e o intervalo entre
  tiros a ≤ 12 ticks (spray = M1 segurado).
  **Calibração na Mirage (tem `buttons`, 404 mil ticks no chão, jogador vivo):** W 89,6% / A 96,5% / S 98,3% / D 96,4%
  de acerto por tick (com o jogador se movendo: 96,5 / 95,0 / 98,3 / 95,1%); precisão W 0,97, A 0,93, D 0,92, S 0,88.
  W perde revocação (75%) porque 90% dos W não vistos são com velocidade 0 (segurando W no freeze time ou contra a
  parede: não dá para ver pela física). Limiar 3/5/7/9 → 95,26/95,24/94,15/92,46% de média: 5 tem quase o mesmo acerto
  e menos tecla fantasma. Ctrl 100%. Shift: precisão 0,97, revocação 0,45 (Shift parado/acelerando não aparece).
  M1: precisão 0,90, revocação 0,32 (cliques sem tiro, segurar depois do último tiro).
  **Na FACEIT da Dust2** (estimado): 32 de 34 counter-strafes mostram A e D nos 300 ms antes do tiro (Mirage com
  `buttons` de verdade: 9 de 11) e 17 de 20 tiros imprecisos têm W/A/S/D no clique.
  Navegador: selo "estimado" no teclado (com a explicação no `title`), "provavelmente" na frase do cartão e uma nota
  nas faixas de teclas; demo sem teclas nenhuma → o teclado vira o aviso "Esta demo não grava as teclas".
- **Granadas (CS-13):** tudo é função do tick (pausar/voltar mostra o estado exato). Trajetória = tubo fino
  (raio 3 u, 6 lados; linha de 1 px sumia contra a areia) com `setDrawRange` até o ponto do tick atual, mais
  1,5 s depois de pousar com fade; na visão de quem jogou, os primeiros 80 u são pulados (senão o tubo cobre a tela).
  Projéteis em voo = um `InstancedMesh`. Smoke = nuvem low-poly (8 icosaedros numa geometria, `flatShading`,
  ~144 u de raio × ~130 u de altura, opacidade 0,93, cresce em 1 s e some em 2 s); fogo = disco laranja (125 u) rente
  ao chão; flash/HE = esfera que estoura em ~0,3 s. Com `prefers-reduced-motion` a nuvem/fogo aparecem sem crescer.
- Câmera "de cima" faz `lookAt` no alvo a cada frame (antes só a câmera livre orientava a vista, e entrar direto
  em `?cam=top` deixava a câmera olhando para o horizonte).
- **Arma na mão (CS-30, `models.ensure_viewmodels` + `app.js`):**
  - Braços: do próprio agente (`firstperson_default_gloves_arms` + `firstperson_sleeves`). As animações de 1ª pessoa
    ficam em `animation/anims/viewmodel/<tipo>/<pasta>/*.vnmclip_c` (674 clipes; `-l -f` lista em < 1 s). `pick_clips`
    escolhe `idle`/`shoot` (`shoot1_`, `light_miss1_` na faca, `throw_overhand_` na granada, `plant_` na C4)/`reload`/
    `draw` de cada pasta; `VIEWMODELS` liga o nome da arma no tick → modelo em `weapons/models/` + pasta (M4A1-S e USP-S
    usam `_default_rifle`/`_default_pistol`).
  - Uma exportação do agente por time com os 225 clipes de todas as armas (~10 s) → `<agente>_arms.glb` (só malha,
    ~1 MB) + `<agente>/<modelo>.glb` por arma (só nós + as 4 animações, sem pernas nem escala: 0,3–1,6 MB). Carregar
    tudo junto dava 61 MB por time.
  - O clipe mexe nos ossos dos braços **e** no esqueleto da arma (`animation/skeletons/weapons/<esq>.vnmskel`:
    `weapon`, `weapon_offset`, `bolt`, `clip`...). Os dois lados são renomeados para `<esq>__<osso>` e o navegador
    liga a malha da arma (glb da arma, que só sai com esqueleto se pedir `--gltf_export_animations`) nesses ossos.
  - Espaço de 1ª pessoa: metros, **olho na origem**, frente +Z, cima +Y, direita −X. No clipe, o osso `weapon` da arma
    fica parado na origem do esqueleto dela. **Onde a arma vai (CS-43):** o osso `weapon` da arma = o osso **`wpn`**
    dos braços, que os clipes de 1ª pessoa animam. É o attachment `weapon` do agente (parent `wpn`, deslocamento
    zero; `.vmdl` descompilado com `Source2Viewer-CLI --vpk_filepath agents/models/<agente>/<agente>.vmdl_c -d`, que
    despeja ~600 MB de animações junto), e a mesma regra vale na 3ª pessoa (lá o `wpn` fica na mão do boneco inteiro).
    Medido: o cabo (`ag1_hand_r`) cai a 0,5–3 cm da palma em todos os quadros de idle/tiro/saque; parado, o cano
    aponta para a mira (AK −0,7°, Glock −0,6°); a Karambit fica invertida, a granada sai da mão no arremesso e a C4
    desce ao plantar. **Não** prender a arma rigidamente à mão: a CS-42 usava o attachment `weapon_hand_r`
    (`hand_R`, (−2,6; −1,4; 0) pol., 180° em Z) e o cano subia ~24°, como se a arma travasse no meio do saque.
  - **Posição (CS-58):** `VM_PRESETS` = `viewmodel_presetpos` (fov, offset x, y, z): 1 Desktop 60/1/1/−1, **2 Couch
    54/0/0/−1,5 (padrão)**, 3 Classic 68/2,5/0/−1,5. O `viewmodel_fov` é horizontal em 4:3, como o `fov` (`vfovOf`:
    54 → 41,8° vertical); os offsets (unidades do jogo, x direita, y frente, z cima) movem o `holder` dos braços em
    metros (×0,0254, frente = −Z da câmera). Antes era 68° usado direto como vertical, sem offsets: a arma saía ~1,8×
    menor que no preset 2 e parecia longe da tela. Setting `vmpos` ('1'/'2'/'3') no `localStorage`.
  - Cena própria (`vmScene`, câmera com o FOV do preset) desenhada depois do mapa com `clearDepth`,
    então a arma nunca atravessa parede. Só na câmera "Visão", com o jogador vivo. Carregada sob demanda na troca de
    arma; o servidor lê esses arquivos do disco quando o navegador pede (`Path` em `files`).
  - Animação no relógio da demo: `draw` na troca (se estiver tocando; pausado entra direto no `idle`), `shoot` nos
    `meta.shots` do jogador, `reload` na borda de subida do R (`keys`).
- **Lista de jogadores (CS-33):** `paintRoster` roda a cada frame mas só mexe no DOM da linha cuja assinatura
  (lado, vivo, HP, arma, K/D, câmera) mudou; as teclas são refeitas quando muda quem está em cada lado (troca no
  intervalo). `slots[k]` = jogador da tecla k+1. K/D conta `meta.kills` até o tick (suicídio não conta abate).
  Com o cartão do erro aberto em tela baixa (≤ 940 px) a lista TR some para não cobrir o cartão.
- **Layout "Transmissão" (CS-59):** `#stage` ocupa a janela inteira (o renderer também) e a `.bar` é uma faixa
  absoluta por cima, com degradê; `--dock` = altura dela, medida por um `ResizeObserver`, e tudo o que fica embaixo
  (listas, painel do jogador, cartões, configurações, lista de erros) se posiciona com `calc(var(--dock) + 8px)`.
  - Placar: `roundSide` do round atual decide qual lado é "nós" (`score`), e `paintPips` desenha um tracinho por
    jogador presente em cada lado (vivo/morto), refeito só quando muda.
  - Listas TR/CT: dois `aside.roster` (`#rgT`, `#rgCT`); o lado CT é espelhado com `order` no CSS e a barra de vida
    (`.hpbar`) virou o fundo da linha (`scaleX` com origem à direita no CT).
  - Painel do jogador (`.obs`): `#hud` (vida, nome, arma, `#hudKD` vindo do `paintRoster`), `#speedo` e `#keys` juntos;
    some quando não há nada a mostrar (câmera de fora sem teclas).
  - Cartão Coach: `buildCoachList` (no `refreshPlayer`) junta erros (sem os bons) e duelos do jogador da câmera por
    início; `paintCoach` (no laço) escolhe o item cuja janela contém o tick — vários ao mesmo tempo: o que começou por
    último, para "Próximo" avançar — senão o próximo, e só mexe no DOM quando muda (`pov|índice|agora|tamanho`).
  - Botão "1× · Visão" (`#moreBtn`): `paintMoreLbl` no `setRate`/`setCam`; o menu `#more` usa o mesmo `body.more-on` do
    antigo botão ⋯ do celular. `#rounds` continua no DOM, escondido (os botões são criados para o resto do código).
  - Celular (≤ 760 px): `#povSel` aparece no topo, o cartão Coach mostra só `.cfoot`, a linha do tempo vai para uma
    linha própria (`order: -1`).
- **Configurações (CS-34):** `settings` em `localStorage` (`cs2coach.settings.v1`, com `try/catch`: sem storage vale só
  na sessão); `applySetting` liga cada opção (classes `labels-off`, `keys-off`, `speedo-off`, `xhair-off` no `body`,
  `tracers.visible`, FOV). O FOV é o horizontal em 4:3 como no CS2 e vira vertical para o three
  (`2·atan(tan(h/2)·3/4)`: 90° → 73,7°). A ajuda (`?`) é gerada de `SHORTCUTS`, a única lista de atalhos.
  `Esc` fecha primeiro a ajuda, depois as configurações, depois cartão/painel, e funciona com foco no controle de FOV.
- **Seguir ao morrer / clicar (CS-35):** `checkFollow` roda a cada frame antes da câmera: borda vivo→morto do jogador
  da câmera, tocando para frente, fora de `activeMistake` → agenda a troca para o tick da morte + 96 (`FOLLOW_DELAY`);
  trocar de jogador ou voltar no tempo cancela. Sem matador vivo (ou com "próximo do time") vai para o 1º vivo do
  mesmo lado na ordem das teclas. Clique: cada jogador guarda a projeção do pé e da cabeça (`pl.scr`); vale o segmento
  mais perto do clique até 40 px (`PICK_PX`), e só se o ponteiro andou ≤ 5 px (arrastar a câmera não conta).
- **Câmeras (CS-36):** `CAMS = pov, third, free, fly, top, map`. *3ª pessoa*: olho − 1,5·mira + 0,32 para a direita
  + 0,18 para cima (unidades da cena = 100 u) e olha 6 à frente da mira; o raio olho→câmera vai contra o mapa e a câmera
  para 18 u antes do que bater. O raio usa **three-mesh-bvh 0.8.3** (vendor, MIT): a BVH é feita na 1ª vez que a 3ª
  pessoa abre (Mirage com textura: ~0,4 s no swiftshader) com `indirect: true`, que não reordena o índice (o mapa com
  textura depende dos grupos de material). Na nuvem de pontos não há colisão. *Voo*: yaw/pitch próprios, começa onde o
  jogador estava (se vier da Visão/3ª pessoa) ou onde a câmera estava; anda no tempo real (não no da demo), então
  funciona pausado. *Mapa*: caixa das posições vivas (amostra a cada 8 frames), altura para caber no FOV, OrbitControls
  com rotação desligada e o botão esquerdo/um dedo fazendo pan. *Cima* e *Mapa* ficam com o norte do CS (+Y) para cima.
  WASD/E/Q/Shift só valem no Voo (E e Q voltam a ser "próximo erro" e "jogador anterior" fora dele).
- **Duelo / visão do adversário (CS-37):** `meta.mistakes[].opp` = índice do adversário (−1 se não há): a vítima do
  `player_hurt` do mesmo tick, senão `playback.pick_opponent` = inimigo vivo no tick anterior com o menor ângulo entre a
  mira (yaw/pitch) e a cabeça (Z + 64 − 18·duck), até 45° (`OPP_MAX_ANGLE`). Mirage, jogador "123": 51 de 54 primeiros
  tiros com adversário. Fora de um erro, o navegador escolhe o inimigo vivo mais perto da mira (≤ 60°, senão o mais
  perto) e só revê a escolha a cada 32 ticks. Câmera de duelo: atrás (1,4 + 0,08·distância, até 3,2) e acima
  (0,9 + 0,05·distância, até 2,2) do jogador, 0,45 para o lado, olhando 55% do caminho até o adversário; o mesmo raio
  da 3ª pessoa evita parede. (A versão "de lado" foi descartada: em duelo longo a câmera precisava ficar dentro de
  parede para caber os dois.) Visão do adversário: `pipCam` renderizada com `setViewport`/`setScissor` no retângulo do
  `#pip` (a moldura HTML fica por cima), escondendo o corpo dele; custa um segundo render por frame só com a janela aberta.
- **Radar (CS-38):** o fundo é o próprio mapa renderizado uma vez por uma `OrthographicCamera` de cima (512 px, sem
  céu/névoa, jogadores e granadas escondidos) para um `WebGLRenderTarget`, lido com `readRenderTargetPixels` (de baixo
  para cima: as linhas são invertidas) e passado para um canvas 2D com filtro mais escuro. A câmera fica 160 u acima
  do jogador mais alto da partida (`mapBox`), então telhados mais altos que isso não entram e os corredores aparecem.
  Funciona com mapa, mapa com textura e nuvem de pontos, sem arquivo novo da Valve. O quadrado é a caixa das posições
  dos jogadores com 8% de folga. Pontos/mira/efeitos são redesenhados no canvas 2D a cada frame.
- **Linha do tempo (CS-39):** `meta.bombs` = `{t, type, p}`. Todas as marcas entram em `tlEvents` (abate/morte do
  jogador analisado, bomba, erros) e o tooltip mostra o evento a até 6 px do cursor ou o relógio do round naquele ponto;
  só com mouse (`pointerType`), nunca no toque. Abates/morte por round contam do início do freeze até o próximo round.
- **Scope (CS-62):** `SCOPE` = FOV de cada nível de zoom por arma (horizontal em 4:3, como o `fov`: AWP 40/10,
  SSG 08 / G3SG1 / SCAR-20 40/15, AUG / SG 553 45). `scopeFov` lê `zoom` do `flags`; `paintScope` troca o FOV da
  câmera e a classe `body.scoped` só quando muda (a mudança do FOV nas Configurações força o laço a reaplicar).
  A luneta é um `div.scope` com `radial-gradient(circle closest-side, …)` (círculo com a altura da tela, preto em
  volta) + duas linhas de 1 px; `.dot` = ponto vermelho da AUG/SG 553. Sem viewmodel e sem `.crosshair` com scope.
- `window.cs2coach` expõe `seek`, `tick`, `camFov`, `findScoped`, `tracerLens`, `playMistake`, `grenades`, `effects`, `setNades`, `setPov`, `pov`, `cam`,
  `setCam`, `slots`, `settings`, `setSetting`, `momentUrl`, `screenOf` (testes e depuração).
- `report/vendor/` também tem `loaders/GLTFLoader.js`, `utils/SkeletonUtils.js` e `utils/BufferGeometryUtils.js`
  (three r170) e `bvh/three-mesh-bvh.module.js` (0.8.3, CS-36), mapeados no importmap do `index.html`.

**Limitações**: o mapa com texturas é opcional (`--textures`) e usa só a textura de cor: camadas de blend
(segunda textura pintada por vértice), normal map e detalhes não entram; alguns decals de sujeira com
transparência aparecem como manchas escuras ao pé das paredes; os agentes são sempre o padrão do time (SAS/Phoenix),
não seguram arma em 3ª pessoa, não pulam (não há "no ar" nos frames) e o tronco não gira separado das pernas;
na arma na mão o idle é uma pose parada (um quadro só no clipe; no jogo há balanço de câmera/arma ao andar), facadas e
arremessos de granada não animam (só tiros de arma de fogo estão em `meta.shots`) e não há mira de AWP;
cores por nome de malha (Nuke: telhados de metal saem cor de telha porque o nome tem "roof"); no Ancient a copa
das árvores esconde boa parte do mapa na câmera de cima;
a interpolação é linear entre frames de 2 ticks. Granadas: o fogo é um disco no ponto do `inferno_startburn`
(o espalhamento real das chamas e o "buraco" que uma HE abre na smoke não estão na demo por eventos); a smoke não
se molda às paredes; os rótulos de nome aparecem por cima da smoke (como já acontecia com paredes).

## Fase 3: visibilidade (como funciona)

**Linha de visão (`visibility.py`, CS-7).** `Visibility.from_cs2map(maps/<mapa>.cs2map)` monta uma BVH linear dos
triângulos do mapa (os mesmos do visualizador) e `blocked(a, b)` / `visible(a, b)` respondem para muitos segmentos de
uma vez. Sem biblioteca nova (Python 3.14 não tem embree/trimesh rápido): numpy puro.
- **BVH:** triângulos ordenados pela curva de Morton do centroide, folhas de 8 (`LEAF`), árvore binária completa
  montada de baixo para cima (0,4 s para 1 M triângulos). Folhas que sobram repetem o último triângulo.
- **Consulta:** em largura e vetorizada. Desce todos os raios até o nível de corte (`CUT_DEPTH` = 8 níveis acima das
  folhas), ordena as subárvores de cada raio pela distância e as visita em rodadas (1ª, 2ª, 3ª–4ª, 5ª–8ª…); o raio sai
  na primeira parede. Nas folhas, Möller–Trumbore. O primeiro e o último 1 u do segmento ficam de fora (`EPS`).
  Dust2: ~14 mil raios/s (sem a parada antecipada eram 6 mil; os raios entre inimigos têm ~3000 u e 98% batem).
- **Pontos:** `eye` = Z + 64 − 18·duck; `chest` = Z + 46 − 12,6·duck. "A vê B" = olho de A vê a cabeça **ou** o peito de B.
- **Smoke:** `through_smoke(a, b, ticks, smokes)` com `MatchData.effects` (`type == "smoke"`): esfera de 130 u
  (`SMOKE_RADIUS`) centrada 60 u acima da detonação, ativa de `start` a `end`.
- **Validação contra o `approximate_spotted_by` (Dust2, 24 rounds, pares de inimigos vivos a cada 16 ticks:
  272 mil pares, 544 mil raios em 38 s):**

  | | mesmo tick | tolerando ±32 ticks |
  |---|---|---|
  | jogo diz "vendo", nós dizemos bloqueado (falso bloqueado) | 12,7% | **2,7%** |
  | nós dizemos visível (sem smoke), jogo não marca | 50,1% | 32,1% |

  O falso bloqueado é quase todo **atraso** do `spotted` (93% têm linha de visão até 32 ticks antes/depois); onde
  ele sobra fica nas portas de madeira (Mid, B, Long), que vêm fechadas no mapa exportado. Malha sem simplificar
  (células de 2 u e 0,5 u, 2,2 M e 3,7 M triângulos) dá o mesmo resultado: não são frestas fechadas pela
  simplificação. Do "falso visível", 36% atravessavam smoke (agora filtrado) e parte é atraso; o resto é o jogo não
  marcando com a linha livre (o `spotted` deve usar mais do que geometria). Para duelos isso é o lado seguro: a
  geometria quase nunca esconde quem estava à vista.
- Limitações: portas e props são os do mapa exportado (estado inicial); molotov e flash não bloqueiam; só a Dust2 foi
  validada (é a única demo); a smoke é uma esfera (não se molda às paredes nem abre com HE).

**Duelos (`detectors/duels.py`, CS-19).** Par de inimigos (a, b) que passam a se ver.
- **Amostragem:** a cada `duel_step_ticks` (8 = 125 ms) mais o tick **anterior** a cada dano e morte (no tick do
  abate a vítima já está morta), pares de inimigos vivos até `duel_max_dist` (4500 u). Visão = 1 raio olho↔olho
  (simétrico: a cabeça de um aparece para o outro), sem smoke no caminho.
- **Duelo:** amostras visíveis seguidas do mesmo par, juntando buracos de até `duel_gap_ticks` (1 s: jiggle e peek
  curto não separam). O início é refinado de 2 em 2 ticks. Fim = morte de um dos dois (até 1 s depois da última visão),
  senão a última visão, limitado a `duel_post_round_ticks` (7 s) depois do `round_end` (exit frags contam; o freeze
  seguinte não).
- **`winner`** = quem matou o outro; morte por outro jogador/granada = sem vencedor.
- **Quem viu, reação, exposição e mira (CS-45):** `*_saw_tick` = primeiro tick (de 24 ticks antes do início até 5 s
  depois) com o outro a até `duel_fov_deg`/2 da mira na horizontal (106° = o FOV 90 do CS2 medido em 4:3, na tela 16:9)
  **e** linha de visão do olho até a cabeça ou o peito, sem smoke; os candidatos são testados em lotes (13 s para os
  313 duelos). **`first_seen_by`** = o menor `*_saw_tick`; empate = a mira mais perto da cabeça do outro; nenhum = quem
  tinha o outro no FOV no início. Dust2: **89% dos duelos são empate** (a linha de visão é mútua; a vantagem de quem dá
  o peek vem do atraso de rede, que não está na demo), então o que separa os dois é para onde cada um mirava. Reação
  mediana **328 ms** (p25–p75 234–438), exposição mediana 320 ms, mira mediana a 2,6° de lado e 0,6° de altura; quem
  vê primeiro vence 68% dos decididos (era 71% com o critério antigo, só pelo ângulo no início).
- **Conferido na Dust2 (24 rounds):** 313 duelos em ~15 s (13 por round; 52% terminam em abate). **93,1% dos 174
  abates com arma de fogo caem num duelo vencido pelo matador**; os 12 de fora: 9 através de smoke, 2 sem linha de
  visão (wallbang/porta fechada no mapa exportado) e 1 "worldent". **Quem vê primeiro vence 71% dos duelos decididos.**
  Passos testados: com 16 ticks e sem os ticks de dano/morte, peeks de 4–8 ticks que matavam ficavam fora (88,5%);
  sem o pós-round, os exit frags ficavam fora.
- `cs2coach analyze` calcula os duelos sempre que o mapa existe (ou dá para extrair); `--no-duels` desliga
  (22,6 s × 4,9 s na Dust2). O visualizador calcula uma vez no `prepare` (CS-51) e passa a tabela para o `analyze`
  (`duels=`) e para o `build_playback` (`meta.duels`: `{round, t0, t1, a, b, first, winner, a_shot, b_shot, dist}`,
  jogadores por índice, −1/None quando não há; `meta.duel_summary` = o resumo do relatório).

---

## Fase 5: coach (como funciona)

**`coach.py` (CS-10).** `coach(report, player, client=None)` → dicionário com `resumo`, `prioridades` (cada uma:
`titulo`, `por_que`, `evidencia`, `exercicios`, `rever` = `[{comando, o_que_olhar}]`), `plano_de_treino`, mais
`player`, `nick` e `model`. O CLI põe isso em `report["coach"]` (chave nova; ausente sem o coach).
- **O que vai para a API** (`build_payload`): mapa, rounds, nick, time, `stats`, diagnósticos, armas, momentos para
  rever (com o comando) e duelos do jogador, mais o `lobby`. **Sem SteamID e sem caminho de arquivo.** JSON com
  `sort_keys` (a mesma partida gera o mesmo pedido).
- **Chamada:** `client.beta.messages.create` com `claude-opus-5-5`, `output_config = {effort: "high", format:
  json_schema}` (`SCHEMA`: a resposta sempre valida) e `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`:
  se o modelo recusar por política, o servidor tenta outro na mesma chamada). Thinking adaptativo (padrão do modelo).
  `effort` alto porque a análise cruza números com o lobby; o padrão do modelo é `medium`.
- **Defesas:** `stop_reason` `refusal`/`max_tokens` e JSON inválido viram `CoachError` com mensagem em português;
  comandos em `rever` que não estão nos momentos enviados são descartados (o modelo não inventa tick); erros do SDK
  (sem chave, chave inválida, limite, rede) viram mensagens em português (`explain_api_error`).
- **HTML:** card "Coach" no topo de `.p-detail` do jogador do coach, com os componentes do relatório (`card`,
  `section-title`, `<code>` dos comandos); texto da API escapado pelo Jinja; títulos longos quebram (`overflow-wrap`).
- **Testes** (`tests/test_coach.py`): um `FakeClient` com o mesmo `beta.messages.create` (nada sai para a rede) confere
  o pedido (modelo, schema, effort, fallback, sem SteamID), a resposta, as falhas, o filtro de tick, o HTML e a CLI.
- Limitações: um jogador por chamada; o texto depende dos números do relatório (a Fase 3 ainda não filtra só duelos
  nas métricas da Fase 1); ainda não houve chamada real (não há chave nesta máquina): o formato foi conferido pela
  documentação do SDK 1.14 e pelos testes.

**Fantasma do counter-strafe (`ghost.py`, CS-46).** `simulate_stop(vx, vy, v_máx, limite)` para tick a tick com a
física do chão do Source: atrito `max(v, 80)·5,2/64` (como no `keys_estimate.py`) e depois a tecla oposta,
`sv_accelerate` 5,5 × v_máx/64 por tick contra o movimento, soltando quando a velocidade cruza zero. `ghost_track`
monta o caminho a partir da posição e da velocidade reais (módulo do `speed`, que vem do `velocity_X/Y`; a direção do
deslocamento) e `playback.add_ghosts` escolhe o início: o tick em que o jogador viu o adversário (CS-45, até 2 s antes
do clique); senão, nas paradas lentas, o último tick "correndo"; senão, 250 ms antes do clique.
- **Calibração (Dust2, sem `buttons`):** nos 220 primeiros tiros COUNTER_STRAFE, simulando a partir do último tick
  "correndo", o tick em que fica preciso bate com o real (`stop_ticks`) com erro ≤ 1 tick em **88%**, sem viés (erro
  médio +0,01; mediana 4 × 4). 5,5 é o melhor valor (5,0: 88%, 6,0: 84%, 6,5: 83%). Os 9% fora pararam 2–4 ticks mais
  rápido que a física permite e não são agachar, trocar de arma nem sair do chão — provavelmente o subtick do CS2.
  Controle: as paradas PAROU_DEVAGAR batem com a simulação **sem** tecla oposta (mediana 9,5 × 10) e não com ela.
  A velocidade pela diferença de posição sai 31 u/s abaixo do `speed` (atrasada meio tick); com ela a simulação parava
  1 tick cedo (84%). Falta conferir numa demo com `buttons` (Mirage), como pede a task.
- Dust2 (Pott3rzinho): os 27 erros de movimento ganham fantasma; com counter-strafe ele estaria preciso antes do clique
  em todos (folga mediana 203 ms) e antes do tiro do adversário em 10 de 11.

---

## Roadmap detalhado

### Fase 2: crosshair placement + spray
**Crosshair placement**
- Precisa da Fase 3 (visibilidade) para ser exato. Versão inicial: usar o tick de `player_hurt`/
  `player_death` e voltar até o tick em que o inimigo entrou no campo de visão (flag `spotted`/
  `entity_spotted` + FOV), ou usar a checagem de visibilidade do awpy (`.tri` dos mapas).
- Métricas: ângulo entre mira e cabeça do inimigo nesse tick (separar **pitch** = altura e
  **yaw** = lateral), graus de flick necessários, tempo até o 1º dano.
- Dados: `pitch`, `yaw`, `X/Y/Z` dos dois jogadores. A cabeça fica ~64 u acima de `Z` em pé e ~46 agachado.

**Spray control**
- Por rajada com ≥ 4 balas: delta de `pitch/yaw` bala a bala vs. compensação ideal
  (inverso do padrão de recoil da arma; usar `aim_punch_angle` para medir o recoil real).
- Métricas: erro por índice de bala (onde o spray "desmonta"), over/under-pull vertical,
  erro horizontal, sprays longos em distância > X u (deveria ser tap/burst).
- Novo módulo: `detectors/spray.py` e tabela `recoil_patterns.py`.

### Fase 3: visibilidade, duelos e peeks
- ~~Integrar a checagem de linha de visão~~ ✅ `visibility.py` (CS-7, acima).
- ~~Criar a tabela `duels`~~ ✅ `detectors/duels.py` (CS-19, acima).
- Peeks: velocidade ao ficar exposto, tempo exposto antes do 1º tiro, quem viu primeiro,
  tipo (wide swing / jiggle / repeek), mortes por exposição desnecessária.
- **Refazer as métricas da Fase 1 só sobre tiros dentro de duelos.**

### Fase 4: sensibilidade + benchmark + ML
- Sens: ler `sensitivity`/`zoom_sensitivity` do cfg do CS2 + DPI informado pelo usuário → eDPI.
- Perfil de flick pelos ângulos: overshoot vs undershoot, nº de microcorreções, velocidade angular.
- Benchmark: processar demos de pros (HLTV) e montar percentis por métrica.
- Modelo (LightGBM) de **chance de vencer o duelo** a partir das features; SHAP mostra
  quais erros custam mais duelos para aquele jogador.

### Fase 5: coach + automação
- ~~LLM (Claude API) recebe o JSON do relatório e escreve o feedback de coach + plano de treino.~~ ✅ `coach.py` (CS-10,
  em "Fase 5: coach (como funciona)").
- Download automático (share codes + Steam API / Game Coordinator) e histórico entre partidas
  (SQLite/Parquet) para mostrar evolução.
- Interface: FastAPI + front (ou Streamlit) no lugar do HTML estático.

---

## Convenções para quem for mexer no código (inclusive o Claude)

- Textos para o usuário (diagnósticos, relatório, CLI) em **português do Brasil**.
- Código, nomes de colunas e funções em inglês/português curto; docstrings em português.
- **Novo detector = novo arquivo em `detectors/` + teste sintético em `tests/`**, com o mesmo padrão:
  recebe DataFrames, devolve DataFrame com colunas novas; sem I/O.
- Novo limiar → `AnalysisConfig` em `config.py`, com comentário explicando a calibração.
- Mudou um limiar? Rode `pytest` e reanalise uma demo conhecida para comparar antes/depois.
- O dicionário de `analyze()` é um contrato: ao adicionar campos, não quebre os existentes
  (o HTML e, no futuro, a API/LLM dependem dele).
- Não commitar `.dem` nem `reports/` (já está no `.gitignore`).
- Atualize a tabela de **Status** e a seção da fase neste arquivo ao concluir cada fase.
- Visualizador 3D: mantenha o layout binário de `replay.py` e o leitor em `report.html` em sincronia
  (os dois leem `layout` do próprio JSON). Teste com `tests/test_replay.py`.
- Texto que vem dos dados (nicks etc.) entra no DOM via `textContent`, nunca `innerHTML`.
