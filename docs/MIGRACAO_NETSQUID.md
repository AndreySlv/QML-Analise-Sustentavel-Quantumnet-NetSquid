# Migração QuantumGERCOM → NetSquid (etapa 1)

Status: **código escrito, NÃO validado** (NetSquid não pôde ser instalado no ambiente de desenvolvimento).
Nada aqui deve ser considerado migrado até `pytest tests/` e o notebook rodarem no ambiente com NetSquid.

## Arquitetura
| Módulo | Papel |
|---|---|
| `quantumnet/netsquid_backend/engine.py` | Motor: `Node` + `QuantumMemory`, `QuantumChannel`/`ClassicalChannel` (perda, atraso, despolarização), tempo simulado |
| `quantumnet/netsquid_backend/protocols.py` | Protocolos NetSquid: EPR por enlace com heralding, swapping, teleporte, correções clássicas |
| `quantumnet/netsquid_backend/config.py` | Parâmetros físicos (canal, memória T1/T2) |
| `quantumnet/netsquid_backend/metrics.py` | Resultados e coletor de métricas (só valores medidos) |
| `quantumnet/netsquid_backend/adapters.py` | Interface de aplicação e `BQCProtocolHandler` (ponto de integração dos protocolos BQC) |
| `quantumnet/components/resource_manager.py` | Topologias, roteamento, slices, reservas por timeslot (preservado do QuantumGERCOM) |
| `quantumnet/components/netsquid_network.py` | Fachada compatível com `Controller` e notebook |
| `quantumnet/components/controller.py` | Preservado, sem alterações |

## Pendente / limitações
- Protocolos BQC (BFK, AC) não implementados: requisição BFK_BQC executa só o transporte (`bqc_executed=False`).
- Portas locais (CNOT/H/medida) são ideais; ruído de porta/medida não modelado.
- Fidelidade → ruído da QNN usa p = 2(1-F), escolha de modelagem documentada.
- Camadas antigas (`Network`, `physical_layer`, etc.) seguem no repositório para os demais notebooks.
