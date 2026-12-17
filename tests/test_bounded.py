from __future__ import annotations

import threading
from enum import IntEnum
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.fake_zemax import FakeBackend
from zemax_mcp.errors import SessionError
from zemax_mcp.zos.jobs import Job
from zemax_mcp.zos.protocol import ZOSBackend
from zemax_mcp.zos.session import ZOSSession
from zemax_mcp.zos.subsystems.bounded import BoundedOptimization


@pytest.fixture
def fixture() -> tuple[BoundedOptimization, Any, Any]:
    cell = SimpleNamespace(
        IsActive=True,
        Solve="Variable",
        Header="Thickness",
        DataType="Double",
        IsReadOnly=False,
        DoubleValue=4.0,
    )
    row = SimpleNamespace(GetCellAt=lambda _: cell)
    lde = SimpleNamespace(NumberOfSurfaces=1, MinColumn=3, MaxColumn=3, GetSurfaceAt=lambda _: row)
    operand = SimpleNamespace(Type="CTVA", Target=10.0, Weight=1.0, Value=4.0)

    def calculate() -> float:
        operand.Value = cell.DoubleValue
        return float(abs(operand.Target - operand.Value))

    mfe = SimpleNamespace(
        NumberOfOperands=1, GetOperandAt=lambda _: operand, CalculateMeritFunction=calculate
    )
    catalogs = SimpleNamespace(GetCatalogsInUse=lambda: [])
    system = SimpleNamespace(
        SystemID=4, MFE=mfe, LDE=lde, SystemData=SimpleNamespace(MaterialCatalogs=catalogs)
    )

    class Column(IntEnum):
        Thickness = 3

    api = SimpleNamespace(Editors=SimpleNamespace(LDE=SimpleNamespace(SurfaceColumn=Column)))
    return BoundedOptimization(lambda: system, lambda: api), cell, system


@pytest.mark.parametrize(
    "bad",
    [
        {"variableNumber": 1, "constraint": "MinOnly", "max": 3},
        {"variableNumber": 1, "constraint": "MinOnly", "min": float("nan")},
        {"variableNumber": 1, "constraint": "MinAndMax", "min": 8, "max": 4},
        {"variableNumber": 2, "constraint": "Unconstrained"},
        {"variableNumber": True, "constraint": "Unconstrained"},
    ],
)
def test_atomic_bounds(fixture: tuple[BoundedOptimization, Any, Any], bad: dict[str, Any]) -> None:
    opt, cell, _ = fixture
    opt.set_variable_constraints([{"variableNumber": 1, "constraint": "MaxOnly", "max": 7}])
    with pytest.raises(ValueError):
        opt.set_variable_constraints([bad])
    with pytest.raises(ValueError):
        opt.set_variable_constraints([{"variableNumber": 1, "constraint": "Unconstrained"}] * 2)
    assert opt.get_variables()["variables"][0]["maximum"] == 7
    assert cell.DoubleValue == 4
    assert opt.constrained_optimize()["final_merit"] == pytest.approx(3)
    assert cell.DoubleValue == 7
    cell.Solve = "Fixed"
    with pytest.raises(ValueError, match="layout"):
        opt.constrained_optimize()
    assert not opt.bounds


def test_restore_failed_probe(fixture: tuple[BoundedOptimization, Any, Any]) -> None:
    opt, cell, system = fixture

    def calculate() -> float:
        if cell.DoubleValue != 4:
            raise ValueError("bad probe")
        return 6.0

    system.MFE.CalculateMeritFunction = calculate
    with pytest.raises(ValueError, match="bad probe"):
        opt.constrained_optimize()
    assert cell.DoubleValue == 4
    with pytest.raises(ValueError, match="bad probe"):
        opt.multistart_optimize(job=Job(), max_trials=1)
    assert cell.DoubleValue == 4
    system.MFE.GetOperandAt(1).Weight = -1
    with pytest.raises(ValueError, match="Lagrange"):
        opt.constrained_optimize()


def test_resume_requires_same_problem(fixture: tuple[BoundedOptimization, Any, Any]) -> None:
    opt, cell, system = fixture
    job = Job()
    job.start()
    job.stop()
    assert opt.multistart_optimize(job=job, max_trials=1)["state"] == "stopped"
    assert cell.DoubleValue == 4
    system.MFE.GetOperandAt(1).Target = 5
    with pytest.raises(ValueError, match="checkpoint"):
        opt.multistart_optimize(job=Job(), resume=True, max_trials=1)


@pytest.mark.parametrize("stop", [True, False])
def test_cancellation_does_not_queue_behind_job(stop: bool) -> None:
    active = threading.Event()
    drained = threading.Event()

    class Backend(FakeBackend):
        def dispatch(self, operation: str, /, **params: Any) -> dict[str, Any]:
            if operation != "multistart_optimize":
                return super().dispatch(operation, **params)
            job = params["job"]
            job.update(worker=threading.get_ident())
            active.set()
            assert job.cancel.wait(5)
            drained.set()
            return {"state": "stopped"}

    with ZOSSession(backend_factory=lambda _: cast(ZOSBackend, Backend())) as session:
        assert session.dispatch("multistart_status")["state"] == "idle"
        assert not session.connected
        assert session.dispatch("multistart_optimize")["running"]
        assert active.wait(2)
        assert (
            session.dispatch("multistart_status")["worker"] == session.status()["worker_thread_id"]
        )
        for name in ("set_surface", "multistart_optimize"):
            with pytest.raises(SessionError, match="running"):
                session.dispatch(name)
        if stop:
            assert session.dispatch("multistart_stop")["state"] == "stopping"
        session.disconnect()
        assert drained.is_set()
        assert session.dispatch("multistart_status")["state"] == "stopped"
