"""Protocolos NetSquid: geração de EPR por enlace, swapping, teleporte e correções clássicas.

Toda a comunicação entre nós passa por canais NetSquid (quânticos e clássicos); o tempo é o
tempo simulado do NetSquid. Operações locais (CNOT, H, medição) são ideais; ruído vem dos canais
(perda, despolarização, atraso) e das memórias (T1/T2).

Sincronização "por nível": ao acordar (por evento OU por um timer de reconferência), cada protocolo
reconfere o estado real (flags e filas das portas) em vez de confiar só em notificações de evento.
Há um prazo por rodada (ctx.deadline) para que falhas reais não gerem espera infinita.
"""
import netsquid as ns
import netsquid.qubits.qubitapi as qapi
from netsquid.components.component import Message
from netsquid.protocols import NodeProtocol, Signals
from netsquid.qubits import ketstates as ks
from netsquid.qubits.operators import CNOT, H, X, Z

POS_L, POS_R, POS_D = 0, 1, 2   # metade do enlace à esquerda / à direita / qubit de dados


def _discard(items):
    for q in items or []:
        if q is not None:
            qapi.discard(q)


def _pop(mem, pos):
    items = mem.pop(positions=[pos])
    return items[0] if items else None


def _expired(ctx):
    return ctx.fail_reason is not None or ns.sim_time() > ctx.deadline


def _wait_success(proto, other):
    """Espera `other.success`. Devolve False se a rodada falhou/expirou."""
    while not other.success:
        if _expired(proto.ctx):
            return False
        yield proto.await_signal(other, Signals.SUCCESS) | proto.await_timer(proto.ctx.poll_ns)
    return True


def _wait_message(proto, key):
    """Espera uma mensagem da caixa de correio `key=(nó, porta)`. Confere antes e a cada despertar."""
    mb = proto.ctx.engine.mailbox
    msg = mb.get(key)
    while msg is None:
        if _expired(proto.ctx):
            return None
        yield mb.expr() | proto.await_timer(proto.ctx.poll_ns)
        msg = mb.get(key)
    return msg


class RoundContext:
    def __init__(self, engine, route, input_name, ket):
        self.engine, self.route, self.k = engine, list(route), len(route) - 1
        self.input_name, self.ket = input_name, ket
        self.link_attempts, self.link_fidelity = {}, {}
        self.teleport_fidelity = None
        self.success = False
        self.fail_reason = None
        self.t_start = ns.sim_time()
        self.t_end = self.t_start
        self.poll_ns = engine.config.poll_ns
        timeouts = sum(engine.link_timeout_ns(a, b) for a, b in zip(route, route[1:]))
        self.deadline = self.t_start + min(engine.config.max_attempts, 50) * timeouts + 1e6
        self.trace = []

    def log(self, msg):
        self.trace.append(f"{ns.sim_time():.0f}ns {msg}")


class LinkSenderProtocol(NodeProtocol):
    """Nó i -> i+1: cria par |Φ+>, guarda uma metade na memória, envia a outra pelo canal quântico
    e espera o ACK clássico (heralding) ou timeout; repete até max_attempts."""

    def __init__(self, node, nbr, hop, ctx):
        super().__init__(node=node, name=f"link_send_{hop}")
        self.nbr, self.hop, self.ctx = nbr, hop, ctx
        self.success = False

    def run(self):
        eng, mem = self.ctx.engine, self.node.qmemory
        qport = self.node.ports[f"qout_{self.nbr}"]
        ckey = (self.node.ID, f"cin_{self.nbr}")
        timeout = eng.link_timeout_ns(self.node.ID, self.nbr)
        for attempt in range(1, eng.config.max_attempts + 1):
            if _expired(self.ctx):
                return
            self.ctx.link_attempts[self.hop] = attempt
            qa, qb = qapi.create_qubits(2)
            qapi.operate(qa, H)
            qapi.operate([qa, qb], CNOT)
            mem.put([qa], positions=[POS_R])
            qport.tx_output(Message([qb]))
            t_end = ns.sim_time() + timeout
            acked = False
            while True:
                remaining = t_end - ns.sim_time()
                if remaining <= 1e-6:
                    acked = eng.mailbox.get(ckey) is not None
                    break
                yield eng.mailbox.expr() | self.await_timer(remaining)
                if eng.mailbox.get(ckey) is not None:
                    acked = True
                    break
            if acked:
                self.ctx.log(f"ack ok hop{self.hop} (tentativa {attempt})")
                self.success = True
                self.send_signal(Signals.SUCCESS)
                return
            _discard([_pop(mem, POS_R)])      # tentativa perdida: descarta e tenta de novo
        self.ctx.fail_reason = f"enlace {self.hop} esgotou {eng.config.max_attempts} tentativas"
        self.send_signal(Signals.FAIL)


class LinkReceiverProtocol(NodeProtocol):
    """Nó i+1: recebe o qubit pelo canal quântico, guarda na memória, mede a fidelidade do par
    (visão de simulador) e envia ACK."""

    def __init__(self, node, nbr, hop, ctx):
        super().__init__(node=node, name=f"link_recv_{hop}")
        self.nbr, self.hop, self.ctx = nbr, hop, ctx
        self.success = False

    def run(self):
        mem = self.node.qmemory
        qkey = (self.node.ID, f"qin_{self.nbr}")
        cport = self.node.ports[f"cout_{self.nbr}"]
        while True:
            msg = yield from _wait_message(self, qkey)
            if msg is None:
                return
            if not msg.items or msg.items[0] is None:
                continue
            _discard([_pop(mem, POS_L)])
            mem.put([msg.items[0]], positions=[POS_L])
            # a metade do remetente já está em POS_R dele (foi guardada antes do envio)
            qa_now = self.ctx.engine.nodes[self.nbr].qmemory.peek([POS_R])[0]
            qb_now = mem.peek([POS_L])[0]
            self.ctx.link_fidelity[self.hop] = float(qapi.fidelity([qa_now, qb_now], ks.b00, squared=True))
            cport.tx_output(Message(["ack"]))
            self.ctx.log(f"qubit recebido hop{self.hop} no nó {self.node.ID}; ack enviado")
            self.success = True
            self.send_signal(Signals.SUCCESS)
            return


class SwapProtocol(NodeProtocol):
    """Nó interior: espera os dois enlaces, mede em base de Bell, combina (XOR) o resultado com a
    correção acumulada que vem do nó anterior e envia UMA mensagem acumulada rumo a Bob."""

    def __init__(self, node, prev, nbr_next, left, right, ctx):
        super().__init__(node=node, name=f"swap_{node.ID}")
        self.prev, self.nbr_next, self.left, self.right, self.ctx = prev, nbr_next, left, right, ctx
        self.success = False
        self.stage = "espera_enlaces"

    def run(self):
        if not (yield from _wait_success(self, self.left)):
            return
        if not (yield from _wait_success(self, self.right)):
            return
        self.stage = "bsm"
        mem = self.node.qmemory
        ql, qr = _pop(mem, POS_L), _pop(mem, POS_R)
        qapi.operate([ql, qr], CNOT)
        qapi.operate(ql, H)
        z = int(qapi.measure(ql)[0])
        x = int(qapi.measure(qr)[0])
        _discard([ql, qr])
        self.stage = "espera_msg"
        self.ctx.log(f"swap nó {self.node.ID}: BSM feita, esperando correção de {self.prev}")
        msg = yield from _wait_message(self, (self.node.ID, f"cin_{self.prev}"))
        if msg is None:
            return
        _, uz, ux = msg.items[0]
        self.node.ports[f"cout_{self.nbr_next}"].tx_output(Message([("corr", z ^ uz, x ^ ux)]))
        self.ctx.log(f"swap nó {self.node.ID}: recebeu de {self.prev}, enviou a {self.nbr_next}")
        self.stage = "feito"
        self.success = True
        self.send_signal(Signals.SUCCESS)


class AliceProtocol(NodeProtocol):
    """Origem: espera o 1º enlace, teleporta o qubit de dados e envia (z, x) ao próximo nó."""

    def __init__(self, node, nbr_next, first_link, ctx):
        super().__init__(node=node, name="alice")
        self.nbr_next, self.first_link, self.ctx = nbr_next, first_link, ctx
        self.success = False

    def run(self):
        if not (yield from _wait_success(self, self.first_link)):
            return
        mem = self.node.qmemory
        d, a = _pop(mem, POS_D), _pop(mem, POS_R)
        qapi.operate([d, a], CNOT)
        qapi.operate(d, H)
        z = int(qapi.measure(d)[0])
        x = int(qapi.measure(a)[0])
        _discard([d, a])
        self.node.ports[f"cout_{self.nbr_next}"].tx_output(Message([("corr", z, x)]))
        self.ctx.log(f"alice enviou correção a {self.nbr_next}")
        self.success = True
        self.send_signal(Signals.SUCCESS)


class BobProtocol(NodeProtocol):
    """Destino: recebe a correção acumulada (swaps + teleporte), aplica Pauli e mede a fidelidade."""

    def __init__(self, node, prev, last_link, ctx):
        super().__init__(node=node, name="bob")
        self.prev, self.last_link, self.ctx = prev, last_link, ctx
        self.got = 0          # mensagens de correção recebidas (diagnóstico; esperado: 1)
        self.stage = "espera_msg"

    def run(self):
        msg = yield from _wait_message(self, (self.node.ID, f"cin_{self.prev}"))
        if msg is None:
            return
        _, zs, xs = msg.items[0]
        self.got = 1
        self.stage = "espera_enlace"
        self.ctx.log("bob recebeu a correção")
        if not (yield from _wait_success(self, self.last_link)):
            return
        q = _pop(self.node.qmemory, POS_L)
        if xs:
            qapi.operate(q, X)
        if zs:
            qapi.operate(q, Z)
        self.ctx.teleport_fidelity = float(qapi.fidelity([q], self.ctx.ket, squared=True))
        _discard([q])
        self.ctx.t_end = ns.sim_time()
        self.ctx.success = True
