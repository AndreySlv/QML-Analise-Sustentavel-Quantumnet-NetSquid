"""Motor de simulação: constrói a rede NetSquid (nós, memórias, canais) e executa transmissões."""
from collections import defaultdict, deque

import numpy as np
import networkx as nx
import netsquid as ns
import netsquid.qubits.qubitapi as qapi
from netsquid.components import ClassicalChannel, QuantumChannel, QuantumMemory
from netsquid.components.models.delaymodels import FibreDelayModel
from netsquid.components.models.qerrormodels import DepolarNoiseModel, FibreLossModel, T1T2NoiseModel
from netsquid.nodes import Node
from netsquid.qubits import ketstates as ks
from netsquid.qubits.qformalism import QFormalism
from pydynaa import Entity, EventExpression, EventType

from .config import BackendConfig
from .metrics import RoundResult, TransferResult
from . import protocols as P

class Mailbox(Entity):
    """Caixa de correio por porta de entrada. A fila interna das portas do NetSquid não retém mensagens
    que chegam quando ninguém está esperando; aqui cada chegada (via handler da porta) é guardada e
    acorda, no mesmo instante simulado, os protocolos que aguardam."""
    arrival = EventType("MAILBOX_ARRIVAL", "uma mensagem chegou a uma porta de entrada")

    def __init__(self):
        super().__init__()
        self.boxes = defaultdict(deque)

    def put(self, key, message):
        self.boxes[key].append(message)
        self._schedule_now(self.arrival)

    def get(self, key):
        box = self.boxes[key]
        return box.popleft() if box else None

    def expr(self):
        return EventExpression(source=self, event_type=self.arrival)


INPUT_STATES = {"s0": ks.s0, "s1": ks.s1, "h0": ks.h0, "h1": ks.h1, "y0": ks.y0, "y1": ks.y1}


class NetSquidEngine:
    def __init__(self, config: BackendConfig = None, seed=None):
        self.config = config or BackendConfig()
        ns.sim_reset()
        if seed is not None:
            ns.set_random_state(seed=seed)
        if self.config.use_density_matrix:
            ns.set_qstate_formalism(QFormalism.DM)
        self.rng = np.random.default_rng(seed)
        self.nodes, self.edge_length = {}, {}
        self.graph = None
        self.mailbox = Mailbox()

    # ---------- construção da rede ----------
    def _memory(self, name):
        m = self.config.memory
        noise = None
        if m.t1_ns > 0 or m.t2_ns > 0:
            noise = [T1T2NoiseModel(T1=m.t1_ns, T2=m.t2_ns) for _ in range(m.num_positions)]
        return QuantumMemory(name, num_positions=m.num_positions, memory_noise_models=noise)

    def build(self, graph: nx.Graph):
        """Cria um Node NetSquid (com QuantumMemory) por vértice e canais quânticos/clássicos por aresta."""
        self.graph, self.nodes, self.edge_length = graph, {}, {}
        for n in graph.nodes:
            ports = []
            for v in graph.neighbors(n):
                ports += [f"qout_{v}", f"qin_{v}", f"cout_{v}", f"cin_{v}"]
            self.nodes[n] = Node(f"node_{n}", ID=int(n), qmemory=self._memory(f"mem_{n}"), port_names=ports)
        self.mailbox = Mailbox()
        for n, node in self.nodes.items():
            for pname, port in node.ports.items():
                if pname.startswith(("qin_", "cin_")):
                    port.bind_input_handler(self._make_handler((int(n), pname)))
        ch = self.config.channel
        for u, v, data in graph.edges(data=True):
            L = float(data.get("length_km", ch.length_km))
            att = float(data.get("attenuation_db_per_km", ch.attenuation_db_per_km))
            p0 = float(data.get("p_loss_init", ch.p_loss_init))
            pdep = float(data.get("depolar_prob", ch.depolar_prob(L)))
            self.edge_length[(u, v)] = self.edge_length[(v, u)] = L
            for a, b in ((u, v), (v, u)):
                models = {"delay_model": FibreDelayModel(c=ch.c_km_s),
                          "quantum_loss_model": FibreLossModel(p_loss_init=p0, p_loss_length=att)}
                if pdep > 0:
                    models["quantum_noise_model"] = DepolarNoiseModel(depolar_rate=pdep, time_independent=True)
                qch = QuantumChannel(f"qch_{a}_{b}", length=L, models=models)
                self.nodes[a].ports[f"qout_{b}"].connect(qch.ports["send"])
                qch.ports["recv"].connect(self.nodes[b].ports[f"qin_{a}"])
                cch = ClassicalChannel(f"cch_{a}_{b}", length=L, models={"delay_model": FibreDelayModel(c=ch.c_km_s)})
                self.nodes[a].ports[f"cout_{b}"].connect(cch.ports["send"])
                cch.ports["recv"].connect(self.nodes[b].ports[f"cin_{a}"])
        return self

    def _make_handler(self, key):
        def handler(message):
            self.mailbox.put(key, message)
        return handler

    # ---------- tempo ----------
    @property
    def now_ns(self):
        return ns.sim_time()

    @property
    def timeslot_index(self):
        return int(self.now_ns // self.config.slot_duration_ns)

    def advance_to(self, t_ns):
        now = ns.sim_time()
        if t_ns > now:
            ns.sim_run(duration=t_ns - now)

    def link_timeout_ns(self, u, v):
        ch = self.config.channel
        delay = self.edge_length[(u, v)] / ch.c_km_s * 1e9
        return 2.0 * delay * self.config.timeout_margin + 1.0

    # ---------- execução ----------
    def _drain_ports(self, route):
        """Descarta mensagens/qubits sobrando nas caixas de entrada (evita vazar estado entre rodadas).
        Devolve {'nó:porta': quantidade} das que tinham algo não lido (diagnóstico)."""
        sobras = {}
        for n in route:
            for pname in self.nodes[n].ports:
                if pname.startswith(("qin_", "cin_")):
                    key = (int(n), pname)
                    msg = self.mailbox.get(key)
                    while msg is not None:
                        sobras[f"{n}:{pname}"] = sobras.get(f"{n}:{pname}", 0) + 1
                        if pname.startswith("qin_"):
                            P._discard(msg.items)
                        msg = self.mailbox.get(key)
        return sobras

    def _clear(self, route):
        self._drain_ports(route)
        for n in route:
            mem = self.nodes[n].qmemory
            for pos in range(self.config.memory.num_positions):
                P._discard(mem.pop(positions=[pos], skip_noise=True))

    def run_round(self, route, input_state=None) -> RoundResult:
        """Transmite UM qubit: EPR em cada enlace -> swaps -> teleporte -> correção -> fidelidade."""
        route = list(route)
        if len(route) < 2:
            raise ValueError("rota precisa de ao menos 2 nós")
        for a, b in zip(route, route[1:]):
            if (a, b) not in self.edge_length:
                raise ValueError(f"aresta ({a},{b}) inexistente na topologia")
        name = input_state or list(INPUT_STATES)[int(self.rng.integers(len(INPUT_STATES)))]
        ctx = P.RoundContext(self, route, name, INPUT_STATES[name])
        self._clear(route)
        (q,) = qapi.create_qubits(1)
        qapi.assign_qstate([q], INPUT_STATES[name])
        self.nodes[route[0]].qmemory.put([q], positions=[P.POS_D])

        k, N = ctx.k, self.nodes
        senders = [P.LinkSenderProtocol(N[route[i]], route[i + 1], i, ctx) for i in range(k)]
        recvs = [P.LinkReceiverProtocol(N[route[i + 1]], route[i], i, ctx) for i in range(k)]
        swaps = [P.SwapProtocol(N[route[i]], route[i - 1], route[i + 1], recvs[i - 1], senders[i], ctx)
                 for i in range(1, k)]
        alice = P.AliceProtocol(N[route[0]], route[1], senders[0], ctx)
        bob = P.BobProtocol(N[route[k]], route[k - 1], recvs[k - 1], ctx)
        allp = senders + recvs + swaps + [alice, bob]
        for p in allp:
            p.start()
        ns.sim_run()                      # roda até esgotar os eventos (tentativas são limitadas)
        for p in allp:
            p.stop()
        sobras = self._drain_ports(route)
        self._clear(route)
        if not ctx.success and ctx.fail_reason is None:
            ctx.fail_reason = (
                "transmissão não concluída | "
                f"enlace(remetente)={[int(p.success) for p in senders]} "
                f"enlace(receptor)={[int(p.success) for p in recvs]} "
                f"swaps={[int(p.success) for p in swaps]} alice={int(alice.success)} "
                f"msgs_bob={bob.got}/1 tentativas={[ctx.link_attempts.get(i) for i in range(k)]} "
                f"nao_lidas={sobras} etapas_swaps={[p.stage for p in swaps]} etapa_bob={bob.stage} "
                f"trace={ctx.trace[-40:]}")
        return RoundResult(route=route, success=ctx.success, input_state=name,
                           teleport_fidelity=ctx.teleport_fidelity if ctx.success else None,
                           link_fidelities=[ctx.link_fidelity[i] for i in sorted(ctx.link_fidelity)],
                           link_attempts=[ctx.link_attempts[i] for i in sorted(ctx.link_attempts)],
                           t_start_ns=ctx.t_start, t_end_ns=ctx.t_end, fail_reason=ctx.fail_reason)

    def run_transfer(self, route, num_qubits=1) -> TransferResult:
        res = TransferResult(route=list(route), num_qubits=num_qubits, t_start_ns=ns.sim_time())
        for _ in range(num_qubits):
            r = self.run_round(route)
            res.rounds.append(r)
            if not r.success:
                break
        res.t_end_ns = max([ns.sim_time()] + [r.t_end_ns for r in res.rounds])
        return res
