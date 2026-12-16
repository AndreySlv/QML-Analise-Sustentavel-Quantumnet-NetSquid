"""Protocolos NetSquid: geração de EPR por enlace, swapping, teleporte e correções clássicas.

Toda a comunicação entre nós passa por canais NetSquid (quânticos e clássicos); o tempo é o
tempo simulado do NetSquid. Operações locais (CNOT, H, medição) são ideais; ruído vem dos canais
(perda, despolarização, atraso) e das memórias (T1/T2).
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


def _wait_success(proto, other):
    """Espera `other.success` (checa a flag antes: sinais passados não são reemitidos)."""
    while not other.success:
        yield proto.await_signal(other, Signals.SUCCESS)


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
        cport = self.node.ports[f"cin_{self.nbr}"]
        timeout = eng.link_timeout_ns(self.node.ID, self.nbr)
        for attempt in range(1, eng.config.max_attempts + 1):
            self.ctx.link_attempts[self.hop] = attempt
            qa, qb = qapi.create_qubits(2)
            qapi.operate(qa, H)
            qapi.operate([qa, qb], CNOT)
            mem.put([qa], positions=[POS_R])
            qport.tx_output(Message([qb]))
            ev = yield self.await_port_input(cport) | self.await_timer(timeout)
            if ev.first_term.value:
                cport.rx_input()
                self.success = True
                self.send_signal(Signals.SUCCESS)
                return
            _discard([_pop(mem, POS_R)])      # tentativa perdida: descarta e tenta de novo
        self.ctx.fail_reason = f"enlace {self.hop} esgotou {eng.config.max_attempts} tentativas"
        self.send_signal(Signals.FAIL)


class LinkReceiverProtocol(NodeProtocol):
    """Nó i+1: recebe o qubit pelo canal quântico, guarda na memória e envia ACK."""

    def __init__(self, node, nbr, hop, ctx):
        super().__init__(node=node, name=f"link_recv_{hop}")
        self.nbr, self.hop, self.ctx = nbr, hop, ctx
        self.success = False

    def run(self):
        mem = self.node.qmemory
        qport = self.node.ports[f"qin_{self.nbr}"]
        cport = self.node.ports[f"cout_{self.nbr}"]
        while True:
            yield self.await_port_input(qport)
            msg = qport.rx_input()
            if msg is None or not msg.items or msg.items[0] is None:
                continue
            _discard([_pop(mem, POS_L)])
            mem.put([msg.items[0]], positions=[POS_L])
            # medição (visão de simulador) da fidelidade do par no instante da chegada, antes de qualquer
            # outro protocolo poder consumir a memória: a metade do remetente já está em POS_R dele
            qa_now = self.ctx.engine.nodes[self.nbr].qmemory.peek([POS_R])[0]
            qb_now = mem.peek([POS_L])[0]
            self.ctx.link_fidelity[self.hop] = float(qapi.fidelity([qa_now, qb_now], ks.b00, squared=True))
            cport.tx_output(Message(["ack"]))
            self.success = True
            self.send_signal(Signals.SUCCESS)
            return


class SwapProtocol(NodeProtocol):
    """Nó interior: espera os dois enlaces, mede em base de Bell e envia (z, x) rumo a Bob."""

    def __init__(self, node, nbr_next, left, right, ctx):
        super().__init__(node=node, name=f"swap_{node.ID}")
        self.nbr_next, self.left, self.right, self.ctx = nbr_next, left, right, ctx
        self.success = False

    def run(self):
        yield from _wait_success(self, self.left)
        yield from _wait_success(self, self.right)
        mem = self.node.qmemory
        ql, qr = _pop(mem, POS_L), _pop(mem, POS_R)
        qapi.operate([ql, qr], CNOT)
        qapi.operate(ql, H)
        z = int(qapi.measure(ql)[0])
        x = int(qapi.measure(qr)[0])
        _discard([ql, qr])
        self.node.ports[f"cout_{self.nbr_next}"].tx_output(Message([("corr", z, x)]))
        self.success = True
        self.send_signal(Signals.SUCCESS)


class ForwardProtocol(NodeProtocol):
    """Nó interior: encaminha mensagens clássicas de correção rumo a Bob."""

    def __init__(self, node, prev, nxt, ctx):
        super().__init__(node=node, name=f"fwd_{node.ID}")
        self.prev, self.nxt, self.ctx = prev, nxt, ctx

    def run(self):
        inp, out = self.node.ports[f"cin_{self.prev}"], self.node.ports[f"cout_{self.nxt}"]
        while True:
            yield self.await_port_input(inp)
            msg = inp.rx_input()
            while msg is not None:
                out.tx_output(Message(list(msg.items)))
                msg = inp.rx_input()


class AliceProtocol(NodeProtocol):
    """Origem: espera o 1º enlace, teleporta o qubit de dados e envia (z, x) a Bob."""

    def __init__(self, node, nbr_next, first_link, ctx):
        super().__init__(node=node, name="alice")
        self.nbr_next, self.first_link, self.ctx = nbr_next, first_link, ctx
        self.success = False

    def run(self):
        yield from _wait_success(self, self.first_link)
        mem = self.node.qmemory
        d, a = _pop(mem, POS_D), _pop(mem, POS_R)
        qapi.operate([d, a], CNOT)
        qapi.operate(d, H)
        z = int(qapi.measure(d)[0])
        x = int(qapi.measure(a)[0])
        _discard([d, a])
        self.node.ports[f"cout_{self.nbr_next}"].tx_output(Message([("corr", z, x)]))
        self.success = True
        self.send_signal(Signals.SUCCESS)


class BobProtocol(NodeProtocol):
    """Destino: acumula as correções (k-1 swaps + 1 teleporte), aplica Pauli e mede a fidelidade."""

    def __init__(self, node, prev, last_link, ctx):
        super().__init__(node=node, name="bob")
        self.prev, self.last_link, self.ctx = prev, last_link, ctx

    def run(self):
        inp = self.node.ports[f"cin_{self.prev}"]
        zs = xs = got = 0
        while got < self.ctx.k:
            yield self.await_port_input(inp)
            msg = inp.rx_input()
            while msg is not None:
                _, z, x = msg.items[0]
                zs ^= z
                xs ^= x
                got += 1
                msg = inp.rx_input()
        yield from _wait_success(self, self.last_link)
        q = _pop(self.node.qmemory, POS_L)
        if xs:
            qapi.operate(q, X)
        if zs:
            qapi.operate(q, Z)
        self.ctx.teleport_fidelity = float(qapi.fidelity([q], self.ctx.ket, squared=True))
        _discard([q])
        self.ctx.t_end = ns.sim_time()
        self.ctx.success = True
