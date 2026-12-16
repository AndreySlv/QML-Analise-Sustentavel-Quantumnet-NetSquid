"""Testes do gerenciador de recursos (sem NetSquid): topologia, slices, rotas e reservas."""
import importlib.util, pathlib

spec = importlib.util.spec_from_file_location(
    "resource_manager", pathlib.Path(__file__).parents[1] / "quantumnet/components/resource_manager.py")
rm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rm)


def make():
    m = rm.ResourceManager()
    m.set_graph(m.build_graph("grade", (4, 4)))
    return m


def test_slices_penalizam_sobreposicao():
    m = make()
    paths = m.run_slice_simulation([3, 12], 0)
    assert paths[0][0] == 3 and paths[0][-1] == 0 and paths[1][0] == 12 and paths[1][-1] == 0
    shared = set(zip(paths[0], paths[0][1:])) & set(zip(paths[1], paths[1][1:]))
    assert len(shared) <= 1


def test_rotas_e_media():
    m = make()
    assert m.short_route_valid(0, 15) is not None
    assert m.get_avg_size_routes() == 6
    assert m.short_route_valid(0, 99) is None


def test_reserva_de_enlaces_por_timeslot():
    m = make()
    r = [0, 1, 2]
    assert m.reserve_route(r, 1, 3, owner="a")
    assert not m.reserve_route([2, 1], 3, 4, owner="b")
    assert m.reserve_route(r, 4, 5, owner="b")
    m.release_route(r, "a")
    assert m.is_route_free(r, 1, 3)
