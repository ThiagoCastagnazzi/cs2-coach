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


DEFAULT_CONFIG = AnalysisConfig()
