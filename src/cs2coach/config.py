"""Limiares e constantes da análise.

Todos os valores aqui são heurísticas calibradas e podem ser ajustadas.
Quando mudar um valor, rode os testes (`pytest`) e reanalise uma demo
conhecida para comparar.
"""

from dataclasses import dataclass

# Demos de CS2 são gravadas a 64 ticks/s (1 tick ≈ 15,6 ms).
TICK_RATE = 64
MS_PER_TICK = 1000 / TICK_RATE


@dataclass(frozen=True)
class AnalysisConfig:
    # Uma arma fica "precisa" abaixo de ~34% da sua velocidade máxima.
    accurate_speed_ratio: float = 0.34

    # Acima disso consideramos que o jogador estava "correndo" (andando rápido).
    fast_speed_ratio: float = 0.75

    # Quantos ticks antes do tiro olhamos para reconstruir a parada.
    lookback_ticks: int = 40  # ~625 ms

    # Desaceleração de "correndo" até "preciso" em até N ticks = counter-strafe.
    # Calibrado em demo real: o counter-strafe típico fica em 4 ticks (~62 ms);
    # só soltar a tecla (atrito) leva 7+ ticks.
    counter_strafe_max_ticks: int = 6

    # Sem atirar por mais de N ticks com a mesma arma = nova rajada.
    burst_gap_ticks: int = 20  # ~310 ms

    # Quantos "piores momentos" listar por jogador no relatório.
    worst_moments: int = 10

    # Mínimo de primeiros tiros para gerar diagnóstico (evita conclusões
    # com amostra pequena).
    min_samples: int = 8

    # Duelos (CS-19, detectors/duels.py). Visão testada a cada N ticks entre inimigos vivos até X u (mais os ticks
    # de dano/morte); o início do duelo é refinado de 2 em 2 ticks. Com 16, peeks de 4–8 ticks que matavam ficavam
    # fora; com 8 (125 ms) a Dust2 de 24 rounds leva ~15 s.
    duel_step_ticks: int = 8
    # Perder a visão por mais que isso (1 s) encerra o duelo; buracos menores (peek curto, jiggle) não.
    duel_gap_ticks: int = 64
    # Pares mais longe que isso não são testados (o maior ângulo jogável da Dust2, Long A, tem ~3000 u).
    duel_max_dist: float = 4500.0
    # Campo de visão horizontal do CS2 em 16:9 (fov 90 é medido em 4:3 → 106° na tela larga): "viu" = o outro dentro
    # de metade disso (53°) da mira na horizontal, com linha de visão (CS-45).
    duel_fov_deg: float = 106.0
    # Pós-round (round_end → próximo round): 7 s, o mp_round_restart_delay padrão. Exit frags acontecem aí; o freeze
    # seguinte não (ninguém se mexe).
    duel_post_round_ticks: int = 448


DEFAULT_CONFIG = AnalysisConfig()
