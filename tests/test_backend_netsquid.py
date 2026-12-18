"""Testes do backend NetSquid: nós/canais/memórias, qubits, emaranhamento, comunicação e métricas.
Exigem netsquid instalado. Nenhum valor é simulado: tudo vem de execuções NetSquid."""
import networkx as nx
import pytest

ns = pytest.importorskip("netsquid")

from netsquid.components import ClassicalChannel, QuantumChannel, QuantumMemory
from netsquid.nodes import Node
from quantumnet.netsquid_backend import BackendConfig, ChannelConfig, MemoryConfig, MetricsCollector
from quantumnet.netsquid_backend.engine import NetSquidEngine


def make_engine(n=2, seed=1, **kw):
    cfg = BackendConfig(**kw)
    return NetSquidEngine(cfg, seed=seed).build(nx.path_graph(n))


def test_rede_usa_nos_canais_e_memorias_netsquid():
    eng = make_engine(3)
    assert all(isinstance(n, Node) for n in eng.nodes.values())
    assert all(isinstance(n.qmemory, QuantumMemory) for n in eng.nodes.values())
    assert eng.nodes[0].ports["qout_1"].connected_port is not None
    assert eng.nodes[1].ports["cin_0"].connected_port is not None
    assert eng.edge_length[(0, 1)] == eng.config.channel.length_km


def test_qubit_e_par_bell_ideal_tem_fidelidade_1():
    import netsquid.qubits.qubitapi as qapi
    from netsquid.qubits import ketstates as ks
    from netsquid.qubits.operators import CNOT, H
    make_engine(2)
    qa, qb = qapi.create_qubits(2)
    qapi.operate(qa, H)
    qapi.operate([qa, qb], CNOT)
    assert qapi.fidelity([qa, qb], ks.b00, squared=True) == pytest.approx(1.0)


def test_comunicacao_alice_bob_ideal():
    eng = make_engine(2, channel=ChannelConfig(length_km=1.0, attenuation_db_per_km=0.0))
    r = eng.run_round([0, 1], input_state="h0")
    assert r.success
    assert r.teleport_fidelity == pytest.approx(1.0, abs=1e-6)
    assert r.link_fidelities == [pytest.approx(1.0, abs=1e-6)]
    assert r.latency_ns > 0          # tempo simulado do NetSquid avançou (atraso do canal)


def test_multihop_com_swapping_ideal():
    eng = make_engine(5, channel=ChannelConfig(length_km=2.0, attenuation_db_per_km=0.0))
    for st in ("s0", "s1", "h0", "h1", "y0", "y1"):
        r = eng.run_round([0, 1, 2, 3, 4], input_state=st)
        assert r.success and r.teleport_fidelity == pytest.approx(1.0, abs=1e-6), st
    assert len(r.link_fidelities) == 4


def test_perda_exige_varias_tentativas_e_ainda_entrega():
    eng = make_engine(2, seed=3, channel=ChannelConfig(length_km=20.0, attenuation_db_per_km=0.5))
    res = eng.run_transfer([0, 1], num_qubits=5)
    assert res.success
    assert res.epr_attempts >= res.epr_links == 5


def test_perda_total_falha_sem_inventar_fidelidade():
    eng = make_engine(2, max_attempts=3, channel=ChannelConfig(p_loss_init=1.0))
    r = eng.run_round([0, 1])
    assert not r.success and r.teleport_fidelity is None and r.fail_reason


def test_despolarizacao_do_canal_reduz_fidelidade():
    eng = make_engine(3, channel=ChannelConfig(length_km=1.0, attenuation_db_per_km=0.0, depolar_prob_per_km=0.1))
    fs = [eng.run_round([0, 1, 2], input_state="h0").teleport_fidelity for _ in range(10)]
    assert all(f is not None for f in fs)
    assert sum(fs) / len(fs) < 0.99


def test_decoerencia_da_memoria_reduz_fidelidade():
    ch = ChannelConfig(length_km=50.0, attenuation_db_per_km=0.0)
    ideal = make_engine(2, channel=ch).run_round([0, 1], input_state="h0")
    noisy = make_engine(2, channel=ch, memory=MemoryConfig(t1_ns=2e5, t2_ns=1e5)).run_round([0, 1], input_state="h0")
    assert ideal.teleport_fidelity == pytest.approx(1.0, abs=1e-6)
    assert noisy.teleport_fidelity < ideal.teleport_fidelity - 1e-3


def test_relogio_avanca_em_tempo_simulado():
    eng = make_engine(2)
    t0 = eng.now_ns
    eng.advance_to(t0 + 5e6)
    assert eng.now_ns == pytest.approx(t0 + 5e6)
    assert eng.timeslot_index >= 5


def test_metricas_vem_das_execucoes():
    eng = make_engine(3, channel=ChannelConfig(length_km=5.0, depolar_prob_per_km=0.01))
    col = MetricsCollector(eng.config)
    res = eng.run_transfer([0, 1, 2], num_qubits=3)
    col.record_transfer(res)
    s = col.summary()
    assert s["transfers"] == 1 and s["epr_links"] == 6
    assert s["mean_teleport_fidelity"] == pytest.approx(sum(res.teleport_fidelities) / 3)
    assert 0.0 < s["mean_teleport_fidelity"] <= 1.0


def test_estresse_rota_longa_sem_travamentos():
    """Regressão: rodadas de 6 saltos não podem travar (mensagens de correção simultâneas)."""
    cfg = dict(channel=ChannelConfig(length_km=10.0, attenuation_db_per_km=0.2, depolar_prob_per_km=0.002),
               memory=MemoryConfig(t1_ns=1e7, t2_ns=5e6), max_attempts=200)
    eng = make_engine(7, seed=512, **cfg)
    rota = list(range(6, -1, -1))
    falhas = [r.fail_reason for r in (eng.run_round(rota) for _ in range(150)) if not r.success]
    assert not falhas, falhas[:3]
