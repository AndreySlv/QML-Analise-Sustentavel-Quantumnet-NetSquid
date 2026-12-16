"""Resultados e coletor de métricas. Só guarda valores medidos pelo motor NetSquid."""
from dataclasses import dataclass, field
from typing import List, Optional
import json


@dataclass
class RoundResult:
    """Transmissão de UM qubit ao longo de uma rota (EPRs por enlace + swaps + teleporte)."""
    route: List[int]
    success: bool
    input_state: str
    teleport_fidelity: Optional[float] = None
    link_fidelities: List[float] = field(default_factory=list)
    link_attempts: List[int] = field(default_factory=list)
    t_start_ns: float = 0.0
    t_end_ns: float = 0.0
    fail_reason: Optional[str] = None

    @property
    def latency_ns(self):
        return self.t_end_ns - self.t_start_ns


@dataclass
class TransferResult:
    route: List[int]
    num_qubits: int
    rounds: List[RoundResult] = field(default_factory=list)
    t_start_ns: float = 0.0
    t_end_ns: float = 0.0

    @property
    def success(self):
        return len(self.rounds) == self.num_qubits and all(r.success for r in self.rounds)

    @property
    def teleport_fidelities(self):
        return [r.teleport_fidelity for r in self.rounds if r.success and r.teleport_fidelity is not None]

    @property
    def mean_fidelity(self):
        f = self.teleport_fidelities
        return sum(f) / len(f) if f else None

    @property
    def epr_attempts(self):
        return sum(sum(r.link_attempts) for r in self.rounds)

    @property
    def epr_links(self):
        return sum(len(r.link_fidelities) for r in self.rounds)

    @property
    def latency_ns(self):
        return self.t_end_ns - self.t_start_ns

    def to_dict(self):
        return {"route": self.route, "num_qubits": self.num_qubits, "success": self.success,
                "mean_fidelity": self.mean_fidelity, "teleport_fidelities": self.teleport_fidelities,
                "epr_attempts": self.epr_attempts, "epr_links": self.epr_links,
                "latency_ns": self.latency_ns,
                "link_fidelities": [r.link_fidelities for r in self.rounds],
                "fail_reasons": [r.fail_reason for r in self.rounds if r.fail_reason]}


class MetricsCollector:
    def __init__(self, config=None):
        self.config = config.to_dict() if hasattr(config, "to_dict") else config
        self.transfers: List[dict] = []

    def record_transfer(self, transfer: TransferResult, request_id=None, protocol=None):
        d = transfer.to_dict()
        d.update({"request_id": request_id, "protocol": protocol})
        self.transfers.append(d)

    def teleport_fidelities(self):
        return [f for t in self.transfers for f in t["teleport_fidelities"]]

    def link_fidelities(self):
        return [f for t in self.transfers for rnd in t["link_fidelities"] for f in rnd]

    @staticmethod
    def _mean(v):
        return sum(v) / len(v) if v else None

    def summary(self):
        n = len(self.transfers)
        ok = sum(1 for t in self.transfers if t["success"])
        return {"transfers": n, "transfers_ok": ok,
                "success_rate": (ok / n) if n else None,
                "mean_teleport_fidelity": self._mean(self.teleport_fidelities()),
                "mean_link_fidelity": self._mean(self.link_fidelities()),
                "epr_attempts": sum(t["epr_attempts"] for t in self.transfers),
                "epr_links": sum(t["epr_links"] for t in self.transfers),
                "mean_latency_ns": self._mean([t["latency_ns"] for t in self.transfers if t["success"]]),
                "mean_route_len": self._mean([len(t["route"]) - 1 for t in self.transfers])}

    def to_json(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"config": self.config, "summary": self.summary(), "transfers": self.transfers}, f, indent=2)
