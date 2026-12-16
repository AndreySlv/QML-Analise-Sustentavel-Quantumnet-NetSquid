"""Gerenciador de recursos do QuantumGERCOM (independente do motor de simulação).

Preserva: criação de topologias, roteamento, cálculo de caminhos por slice (com penalização de
arestas), estatísticas de rotas e reserva de enlaces por janela de timeslots. Não simula física:
isso é responsabilidade do NetSquidEngine.
"""
import networkx as nx


class ResourceManager:
    def __init__(self, graph=None):
        self.graph = graph if graph is not None else nx.Graph()
        self.routes_used = []
        self.final_slice_paths = []
        self._link_reservations = {}   # (u, v) ordenado -> lista de (slot_ini, slot_fim, dono)

    # ---------- topologias ----------
    @staticmethod
    def build_graph(graph_type, dimensions):
        if graph_type == "grade":
            if len(dimensions) != 2:
                raise ValueError("Para topologia 'grade', são necessárias duas dimensões.")
            g = nx.grid_2d_graph(*dimensions)
        elif graph_type == "linha":
            if len(dimensions) != 1:
                raise ValueError("Para topologia 'linha', é necessário um único valor de dimensão.")
            g = nx.path_graph(dimensions[0])
        elif graph_type == "anel":
            if len(dimensions) != 1:
                raise ValueError("Para topologia 'anel', é necessário um único valor de dimensão.")
            g = nx.cycle_graph(dimensions[0])
        else:
            raise ValueError(f"Tipo de grafo '{graph_type}' não suportado.")
        return nx.convert_node_labels_to_integers(g)

    def set_graph(self, graph, edge_length_km=None):
        self.graph = graph
        for e in graph.edges:
            graph.edges[e]["weight"] = 1
            if edge_length_km is not None:
                graph.edges[e]["length_km"] = edge_length_km
        self.routes_used, self._link_reservations = [], {}

    # ---------- slices / roteamento ----------
    def reset_weights(self):
        for e in self.graph.edges:
            self.graph.edges[e]["weight"] = 1

    def calculate_paths(self, clients, server):
        """Um slice por cliente; arestas já usadas são penalizadas (+10) para reduzir sobreposição."""
        slice_paths = []
        weights = nx.get_edge_attributes(self.graph, "weight")
        for client in clients:
            path = nx.shortest_path(self.graph, source=client, target=server, weight="weight")
            slice_paths.append(path)
            for a, b in zip(path, path[1:]):
                weights[(a, b)] = weights.get((a, b), 1) + 10
                if (b, a) in weights:
                    weights[(b, a)] += 10
            nx.set_edge_attributes(self.graph, weights, "weight")
        return slice_paths

    def run_slice_simulation(self, clients, server):
        self.reset_weights()
        self.final_slice_paths = self.calculate_paths(clients, server)
        return self.final_slice_paths

    def short_route_valid(self, alice_id, bob_id, increment_timeslot=True):
        """Menor rota em saltos. Disponibilidade de EPR é resolvida pelo motor (EPR sob demanda)."""
        try:
            route = nx.shortest_path(self.graph, source=alice_id, target=bob_id)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        if increment_timeslot:
            self.routes_used.append(route)
        return route

    def register_route(self, route):
        self.routes_used.append(list(route))

    def get_avg_size_routes(self):
        if not self.routes_used:
            return 0
        return sum(len(r) - 1 for r in self.routes_used) / len(self.routes_used)

    # ---------- reserva de enlaces por timeslot ----------
    @staticmethod
    def _key(u, v):
        return (u, v) if u <= v else (v, u)

    def is_route_free(self, route, slot_start, slot_end):
        for u, v in zip(route, route[1:]):
            for s, e, _ in self._link_reservations.get(self._key(u, v), []):
                if slot_start <= e and s <= slot_end:
                    return False
        return True

    def reserve_route(self, route, slot_start, slot_end, owner=None):
        if not self.is_route_free(route, slot_start, slot_end):
            return False
        for u, v in zip(route, route[1:]):
            self._link_reservations.setdefault(self._key(u, v), []).append((slot_start, slot_end, owner))
        return True

    def release_route(self, route, owner):
        for u, v in zip(route, route[1:]):
            k = self._key(u, v)
            self._link_reservations[k] = [r for r in self._link_reservations.get(k, []) if r[2] != owner]
