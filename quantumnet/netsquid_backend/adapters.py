"""Adaptadores entre a camada de aplicação do QuantumGERCOM e o motor NetSquid.

Protocolos BQC NÃO estão implementados nesta etapa: a interface (BQCProtocolHandler) existe para
registrá-los depois. Sem handler registrado, a requisição executa apenas o transporte real e é
marcada com bqc_executed=False.
"""
from abc import ABC, abstractmethod

KNOWN_BQC_PROTOCOLS = {"BFK_BQC", "AC_BQC", "BQC", "BFK"}


class BQCProtocolHandler(ABC):
    name: str = ""

    @abstractmethod
    def run(self, request: dict, route: list, transport) -> dict:
        """Executa o protocolo. `transport(request, route)` devolve um TransferResult real.
        Deve retornar {'transfer': TransferResult, 'bqc_executed': True, ...}."""


class ApplicationInterface:
    """Substitui a antiga ApplicationLayer: registra protocolos e as fidelidades medidas."""

    def __init__(self):
        self._handlers = {}
        self.route_fidelities = []   # fidelidades de teleporte medidas pelo NetSquid
        self.used_eprs = 0           # EPRs (enlaces) efetivamente estabelecidos e consumidos
        self.used_qubits = 0

    def register_protocol(self, handler: BQCProtocolHandler):
        self._handlers[handler.name] = handler

    def run_app(self, name, request, route, transport):
        handler = self._handlers.get(name)
        if handler is not None:
            out = handler.run(request, route, transport)
        else:
            transfer = transport(request, route)
            out = {"transfer": transfer, "bqc_executed": False,
                   "bqc_status": "não implementado (apenas transporte executado)"
                   if name in KNOWN_BQC_PROTOCOLS else "transporte apenas"}
        t = out["transfer"]
        self.route_fidelities.extend(t.teleport_fidelities)
        self.used_eprs += t.epr_links
        self.used_qubits += t.num_qubits if t.success else len(t.teleport_fidelities)
        return out

    def avg_fidelity_on_applicationlayer(self):
        """Média das fidelidades medidas; None se ainda não houve nenhuma medição."""
        f = self.route_fidelities
        return sum(f) / len(f) if f else None

    def print_route_fidelities(self):
        for i, f in enumerate(self.route_fidelities, 1):
            print(f"Qubit {i}: fidelidade de teleporte = {f:.6f}")
