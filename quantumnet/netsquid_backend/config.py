"""Parâmetros físicos e de simulação. Tempo em nanossegundos, distâncias em km."""
from dataclasses import dataclass, field, asdict


@dataclass
class ChannelConfig:
    length_km: float = 1.0
    attenuation_db_per_km: float = 0.2   # perda em fibra (FibreLossModel.p_loss_length)
    p_loss_init: float = 0.0             # perda fixa de acoplamento (FibreLossModel.p_loss_init)
    depolar_prob_per_km: float = 0.0     # prob. de despolarização por km (por uso do canal)
    c_km_s: float = 200_000.0            # velocidade da luz na fibra (FibreDelayModel)

    def depolar_prob(self, length_km: float) -> float:
        return 1.0 - (1.0 - self.depolar_prob_per_km) ** length_km


@dataclass
class MemoryConfig:
    num_positions: int = 3   # 0 = metade do link à esquerda, 1 = à direita, 2 = qubit de dados
    t1_ns: float = 0.0       # 0 = sem relaxação (convenção do T1T2NoiseModel)
    t2_ns: float = 0.0       # 0 = sem defasagem


@dataclass
class BackendConfig:
    channel: ChannelConfig = field(default_factory=ChannelConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    max_attempts: int = 100            # tentativas de geração de EPR por enlace
    slot_duration_ns: float = 1e6      # duração de um timeslot em tempo simulado
    timeout_margin: float = 1.1        # margem sobre o RTT para dar timeout na tentativa
    poll_ns: float = 1000.0            # reconferência periódica dos protocolos em espera (ns simulados)
    use_density_matrix: bool = True    # formalismo DM (necessário p/ fidelidade determinística com ruído)

    def to_dict(self):
        return asdict(self)
