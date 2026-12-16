"""Backend NetSquid do QuantumGERCOM.

Motor de simulação (nós, canais, memórias, qubits, eventos e tempo) baseado em NetSquid.
O gerenciamento de recursos fica em quantumnet.components.resource_manager.
"""
from .config import BackendConfig, ChannelConfig, MemoryConfig
from .metrics import RoundResult, TransferResult, MetricsCollector
from .adapters import ApplicationInterface, BQCProtocolHandler, KNOWN_BQC_PROTOCOLS

__all__ = [
    "BackendConfig", "ChannelConfig", "MemoryConfig", "RoundResult", "TransferResult",
    "MetricsCollector", "ApplicationInterface", "BQCProtocolHandler",
    "KNOWN_BQC_PROTOCOLS", "NetSquidEngine",
]


def __getattr__(name):  # importação preguiçosa: netsquid só é exigido ao usar o motor
    if name == "NetSquidEngine":
        from .engine import NetSquidEngine
        return NetSquidEngine
    raise AttributeError(name)
