# Quantumnet + NetSquid
## Etapa 1 — Migração da infraestrutura de simulação quântica

### 1. Sobre o projeto

Este projeto tem como objetivo integrar o **NetSquid** à infraestrutura do Quantumnet, substituindo a camada responsável pela simulação dos processos físicos de comunicação quântica, enquanto preserva os mecanismos de gerenciamento de rede já existentes.

A migração faz parte de uma pesquisa sobre os impactos do gerenciamento de recursos e da qualidade da comunicação quântica no desempenho de aplicações de Quantum Machine Learning (QML).

Nesta primeira etapa, o foco foi estabelecer a comunicação entre o Quantumnet, o NetSquid e o PennyLane, permitindo executar simulações de transmissão quântica e avaliar seus efeitos sobre uma aplicação QML.

### 2. Arquitetura da migração

A migração foi organizada de forma a manter as responsabilidades de cada componente:

| Componente | Responsabilidade |
|---|---|
| QuantumGERCOM | Gerenciamento da rede, topologias, slices, roteamento e reservas de recursos. |
| NetSquid | Simulação física dos processos de comunicação quântica. |
| PennyLane | Construção e execução dos circuitos QML. |

O QuantumGERCOM continua responsável pelo gerenciamento lógico da infraestrutura, enquanto o NetSquid assume a simulação dos fenômenos físicos envolvidos na comunicação.

### 3. Funcionalidades migradas

Nesta primeira etapa, foram integrados ao NetSquid:

- Criação e configuração de nós quânticos.
- Modelagem de memórias quânticas e canais de comunicação.
- Simulação de perda, atraso e despolarização.
- Geração de pares EPR com confirmação.
- Entanglement swapping.
- Teleporte quântico.
- Modelagem de decoerência por meio dos parâmetros T1 e T2.
- Controle de eventos e tempo simulado.
- Medição de fidelidade dos processos de comunicação.

### 4. Funcionalidades preservadas no Quantumnet

Os mecanismos de gerenciamento existentes foram mantidos, incluindo:

- Criação e configuração de topologias.
- Gerenciamento de slices.
- Definição de caminhos na rede.
- Roteamento.
- Reserva de enlaces por timeslot.
- Gerenciamento de requisições e prioridades pelo Controller.
- Registro de eventos pelo Logger.
- Coleta e organização de métricas.

Dessa forma, a migração permite utilizar a simulação física do NetSquid sem abandonar a estrutura de gerenciamento de recursos do QuantumGERCOM.

### 5. Validação da primeira etapa

A migração foi validada por meio da execução completa de um notebook experimental, utilizando uma aplicação QML de classificação com duas classes (*Plus e Minus*).

**Resultados obtidos:**

| Métrica | Resultado |
|---|---:|
| Épocas de treinamento | 20 |
| Requisições executadas | 20 |
| Taxa de sucesso | 100% |
| Acurácia de teste | 0,925 |
| F1-score | 0,949 |
| Fidelidade média dos enlaces | 0,979 |
| Fidelidade média do teleporte | 0,8385 |
| Tempo simulado | 20,03 ms |

Durante os experimentos, foram teletransportados 40 qubits, utilizando 240 enlaces de EPR, com 368 tentativas de geração.

Os resultados de fidelidade foram obtidos diretamente das execuções do NetSquid e registrados em:

`results/netsquid_plus_minus_cen2_metrics.json`

A validação demonstrou que o fluxo básico de comunicação quântica está operacional na nova infraestrutura.

### 8. Próximos passos

A continuidade do desenvolvimento seguirá inicialmente estas prioridades:

1. Revisar o mapeamento entre fidelidade da comunicação e ruído aplicado ao QML.
2. Validar experimentalmente a influência da qualidade da comunicação no desempenho do aprendizado.
3. Implementar os protocolos BQC na infraestrutura NetSquid.
4. Adicionar modelos de ruído para operações locais e medições.
5. Avaliar o gerenciamento de recursos com múltiplos slices simultâneos.
6. Investigar mecanismos de purificação de pares EPR.

### 9. Ambiente e dependências

As dependências e configurações de ambiente estão organizadas nos arquivos:

- `setup_env.sh`
- `requirements-netsquid.txt`

A configuração atual fixa `numpy<2.4` para manter a compatibilidade com as dependências utilizadas pelo projeto.

Para mais informações sobre a migração e sua validação, consulte:

`docs/MIGRACAO_NETSQUID.md`

---

**Status da Etapa 1:** infraestrutura básica de simulação quântica integrada e validada.

**Ressalva em aberto:** revisão do mapeamento de fidelidade e ruído na integração entre NetSquid e PennyLane.
