"""Roda rodadas de 6 saltos (parâmetros do notebook) até a 1ª falha e imprime o rastreio.
Uso: .venv/bin/python scripts/diagnostico_rodada.py [max_rodadas]"""
import sys
import networkx as nx
from quantumnet.netsquid_backend import BackendConfig, ChannelConfig, MemoryConfig
from quantumnet.netsquid_backend.engine import NetSquidEngine

N = int(sys.argv[1]) if len(sys.argv) > 1 else 150
cfg = BackendConfig(channel=ChannelConfig(length_km=10.0, attenuation_db_per_km=0.2, depolar_prob_per_km=0.002),
                    memory=MemoryConfig(t1_ns=1e7, t2_ns=5e6), max_attempts=200)
eng = NetSquidEngine(cfg, seed=512).build(nx.path_graph(7))
rota = list(range(6, -1, -1))
for i in range(N):
    r = eng.run_round(rota)
    if not r.success:
        print(f"PRIMEIRA FALHA na rodada {i}")
        print(r.fail_reason.replace("trace=", "\ntrace=").replace("', '", "'\n  '"))
        break
else:
    print(f"{N} rodadas sem falha")
