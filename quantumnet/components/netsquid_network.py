"""Fachada de rede do QuantumGERCOM sobre o motor NetSquid.

Mantém a API usada pelo Controller e pelo notebook Plus-Minus Cen2, mas toda a física (nós,
canais, memórias, EPR, teleporte, ruído, tempo) é executada pelo NetSquid. O que sobra aqui é
gerenciamento: topologia, slices, rotas, timeslots, fila de requisições e métricas.
"""
import networkx as nx

from .host import ClientNode, RegularNode, ServerNode
from .resource_manager import ResourceManager
from ..objects.logger import Logger


class NetSquidNetwork:
    def __init__(self, config=None, seed=None):
        from ..netsquid_backend import ApplicationInterface, BackendConfig, MetricsCollector
        self.config = config or BackendConfig()
        self.seed = seed
        self.engine = None
        self.resources = ResourceManager()
        self.metrics = MetricsCollector(self.config)
        self.application_layer = ApplicationInterface()
        self.logger = Logger.get_instance()
        self.requests_queue = []
        self.request_log = []
        self._hosts, self.node_colors = {}, []
        self.final_slice_paths = []

    # ---------- propriedades usadas pelo Controller ----------
    @property
    def graph(self):
        return self.resources.graph

    @property
    def hosts(self):
        return self._hosts

    @property
    def networklayer(self):
        return self.resources

    # ---------- topologia ----------
    def build_from_graph(self, graph, clients=(), server=None, edge_length_km=None):
        """Cria a rede NetSquid (nós + canais) para um grafo com vértices inteiros."""
        from ..netsquid_backend.engine import NetSquidEngine
        graph = nx.convert_node_labels_to_integers(graph)
        n = graph.number_of_nodes()
        if (server is not None and server >= n) or any(c >= n for c in clients):
            raise ValueError("IDs de clientes ou servidor fora do intervalo de nós da topologia.")
        self.resources.set_graph(graph, edge_length_km)
        self._hosts, self.node_colors = {}, []
        for v in graph.nodes:
            if v == server:
                self._hosts[v] = ServerNode(v)
                self.node_colors.append("green")
            elif v in clients:
                self._hosts[v] = ClientNode(v)
                self.node_colors.append("blue")
            else:
                self._hosts[v] = RegularNode(v)
                self.node_colors.append("lightgray")
        self.engine = NetSquidEngine(self.config, seed=self.seed).build(graph)
        self.logger.log(f"Rede NetSquid criada: {n} nós, {graph.number_of_edges()} enlaces.")
        return self

    def set_topology_for_slices(self, graph_type, dimensions, clients, server, edge_length_km=None):
        g = ResourceManager.build_graph(graph_type, dimensions)
        return self.build_from_graph(g, clients, server, edge_length_km)

    def set_ready_topology(self, topology_name, num_clients, *args, clients=None, server=None):
        return self.set_topology_for_slices(topology_name, tuple(args), list(clients or []), server)

    @classmethod
    def alice_bob(cls, config=None, seed=None, length_km=None):
        """Rede mínima de dois nós: Alice (0) e Bob (1)."""
        net = cls(config=config, seed=seed)
        return net.build_from_graph(nx.path_graph(2), clients=[0], server=1, edge_length_km=length_km)

    def run_slice_simulation(self, clients, server, visualize=True):
        paths = self.resources.run_slice_simulation(clients, server)
        self.final_slice_paths = paths
        print(f"Final Slice Paths for {len(clients)} slices:", paths)
        if visualize:
            self.visualize_slices(clients, server, paths)
        self.logger.log(f"Simulação de slices concluída para {len(clients)} clientes e servidor {server}.")
        return paths

    def visualize_slices(self, clients, server, slice_paths):
        import matplotlib.pyplot as plt
        g = self.graph
        pos = nx.spring_layout(g)
        plt.figure(figsize=(10, 10))
        nx.draw(g, pos, with_labels=True, node_size=500, node_color="lightgray", edge_color="gray")
        nx.draw_networkx_nodes(g, pos, nodelist=[server], node_color="red", label="Server")
        nx.draw_networkx_nodes(g, pos, nodelist=list(clients), node_color="blue", label="Clients")
        colors = plt.cm.tab10.colors
        for i, path in enumerate(slice_paths):
            edges = list(zip(path, path[1:]))
            nx.draw_networkx_edges(g, pos, edgelist=edges, edge_color=colors[i % len(colors)], width=2,
                                   label=f"Slice {i + 1}")
        plt.title("Paths for Slices")
        plt.legend()
        plt.show()

    # ---------- tempo (timeslots derivados do tempo simulado do NetSquid) ----------
    def get_timeslot(self):
        return self.engine.timeslot_index if self.engine else 0

    def timeslot(self):
        """Avança o relógio simulado em um timeslot."""
        self.engine.advance_to(self.engine.now_ns + self.config.slot_duration_ns)

    def restart_network(self):
        """Esvazia as memórias quânticas (EPR sob demanda: não há pré-carga a refazer)."""
        for n in self.engine.nodes:
            self.engine._clear([n])

    # ---------- requisições ----------
    def send_requests_to_controller(self, controller):
        feedback = controller.schedule_requests(self.requests_queue)
        self.requests_queue.clear()
        return feedback

    def _resolve_route(self, request):
        sp = request.get("slice_path")
        if sp:
            route = sp.get("path") if isinstance(sp, dict) else sp
            if not isinstance(route, list) or not route:
                raise ValueError(f"slice_path inválido: {sp}")
            return route
        route = self.resources.short_route_valid(request["alice_id"], request["bob_id"], increment_timeslot=False)
        if not route:
            raise ValueError("Nenhuma rota válida foi encontrada para a requisição.")
        return route

    def _transport(self, request, route):
        return self.engine.run_transfer(route, request["num_qubits"])

    def execute_request(self, request, slice_paths=None):
        route = self._resolve_route(request)
        protocol = request.get("protocol", "generic")
        self.logger.log(f"Executando requisição: {request['alice_id']} -> {request['bob_id']}, protocolo {protocol}, rota {route}")
        out = self.application_layer.run_app(protocol, request, route, self._transport)
        transfer = out["transfer"]
        self.resources.register_route(route)
        self.metrics.record_transfer(transfer, request_id=request.get("id"), protocol=protocol)
        request["status"] = "executado" if transfer.success else "falhou"
        request["bqc_executed"] = out.get("bqc_executed", False)
        request["bqc_status"] = out.get("bqc_status")
        request["mean_fidelity"] = transfer.mean_fidelity
        request["transfer"] = transfer.to_dict()
        self.request_log.append(request)
        return transfer.success

    def execute_scheduled_requests(self, scheduled_requests, slice_paths=None):
        """Executa por timeslot; o timeslot t da época começa em base + (t-1)*duração (tempo NetSquid)."""
        base = self.engine.now_ns
        for ts in sorted(scheduled_requests):
            self.engine.advance_to(base + (ts - 1) * self.config.slot_duration_ns)
            for request in scheduled_requests[ts]:
                ok = self.execute_request(request, slice_paths)
                self.logger.log(f"Requisição {request.get('id')} - {'executado' if ok else 'falhou'}")
        self.requests_queue.clear()   # corrige o reprocessamento acumulado de requisições antigas

    # ---------- métricas ----------
    def get_total_useds_eprs(self):
        return self.application_layer.used_eprs

    def get_metrics(self):
        s = self.metrics.summary()
        return {"Timeslot Total": self.get_timeslot(),
                "Tempo Simulado (ns)": self.engine.now_ns if self.engine else 0,
                "EPRs Usados": self.application_layer.used_eprs,
                "Tentativas de EPR": s["epr_attempts"],
                "Qubits Usados": self.application_layer.used_qubits,
                "Fidelidade Média de Teleporte": s["mean_teleport_fidelity"],
                "Fidelidade Média de Enlace": s["mean_link_fidelity"],
                "Taxa de Sucesso": s["success_rate"],
                "Média de Rotas": self.resources.get_avg_size_routes()}
