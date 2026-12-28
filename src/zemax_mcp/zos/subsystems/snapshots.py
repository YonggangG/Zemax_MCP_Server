"""Private content-addressed checkpoints. Never load or save a vault member in place."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership

from . import mce_mfe
from .bounded import BoundedOptimization
from .exchange import _redirect
from .nsc import NSCSubsystem
from .optimization import OptimizationTolerancingOperations
from .review import coordinates
from .review_models import digest
from .settings_lde import SettingsLDEOperations

Data = dict[str, Any]
LIMIT = 64 << 20
MAX_COUNT = 32
ID = r"[a-f0-9]{64}"
GUARDED = frozenset(
    [
        "optimize",
        "constrained_optimize",
        "multistart_optimize",
        "global_search",
        "hammer",
        "optimization_wizard",
        "merit_wizard",
        "forbes_merit_function",
        "load_merit_function_file",
        "remove_operand",
        "tolerance_wizard",
        "design_lockdown",
    ]
)


def check(ok: Any, why: str) -> None:
    if not ok:
        raise BackendError("snapshot", why)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> bytes:
    check(
        path.is_file() and not _redirect(path) and path.stat().st_nlink == 1,
        "missing or linked artifact",
    )
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    check(0 < len(data) <= LIMIT, "empty or oversized artifact")
    return data


class Vault:
    def __init__(self, root: Path) -> None:
        self.root = root

    def folder(self) -> Path:
        root = self.root
        check(
            root.is_absolute() and ".." not in root.parts and root.is_dir() and root.parent != root,
            "set ZEMAX_MCP_WORKSPACE to an existing private local directory",
        )
        if os.name == "nt":
            import ctypes

            check(
                ctypes.windll.kernel32.GetDriveTypeW(root.anchor) == 3, "fixed local drive required"
            )
        for part in (root, *root.parents):
            check(not _redirect(part), "redirected workspace")
        path = root / ".zemax-snapshots"
        path.mkdir(mode=0o700, exist_ok=True)
        check(not _redirect(path) and path.resolve().parent == root.resolve(), "redirected vault")
        return path

    def path(self, key: str) -> Path:
        check(isinstance(key, str) and re.fullmatch(ID, key), "invalid snapshot ID")
        return self.folder() / (key + ".checkpoint")

    def ids(self) -> list[str]:
        return sorted(
            p.stem for p in self.folder().glob("*.checkpoint") if re.fullmatch(ID, p.stem)
        )

    def reserve(self) -> None:
        check(len(self.ids()) < MAX_COUNT, "snapshot limit reached; preview explicit cleanup")
        check(shutil.disk_usage(self.folder()).free > 3 * LIMIT, "insufficient free space")

    def publish(self, meta: Data, data: bytes) -> str:
        self.reserve()
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as z:
            z.writestr(
                "manifest.json", json.dumps({**meta, "sha256": sha(data)}, allow_nan=False).encode()
            )
            z.writestr("lens.zos", data)
        payload = blob.getvalue()
        check(len(payload) <= LIMIT, "checkpoint exceeds 64 MiB")
        key = sha(payload)
        dest = self.path(key)
        with TemporaryDirectory(dir=self.folder()) as temp:
            staged = Path(temp) / "pending"
            staged.write_bytes(payload)
            check(read(staged) == payload, "staging mismatch")
            if os.name == "nt":
                staged.rename(dest)
            else:
                os.link(staged, dest)
        self.get(key)
        return key

    def get(self, key: str) -> tuple[Data, bytes]:
        payload = read(self.path(key))
        check(sha(payload) == key, "corrupt checkpoint")
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            check(
                z.namelist() == ["manifest.json", "lens.zos"]
                and all(v.compress_type == 0 and v.file_size <= LIMIT for v in z.infolist()),
                "unexpected archive",
            )
            meta = json.loads(z.read("manifest.json"))
            data = z.read("lens.zos")
        check(
            meta["sha256"] == sha(data) and meta["schemaVersion"] == "1.0",
            "invalid lens digest or version",
        )
        return meta, data

    def working(self, data: bytes) -> Path:
        path = self.folder() / ("work-" + secrets.token_hex(16))
        path.mkdir(mode=0o700)
        lens = path / "working.zos"
        with lens.open("xb") as f:
            f.write(data)
        check(read(lens) == data, "working copy mismatch")
        return lens


def compare(left: Any, right: Any, absolute: float = 1e-9, relative: float = 1e-10) -> Data:
    check(
        all(
            type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1
            for v in (absolute, relative)
        ),
        "invalid tolerance",
    )
    changes: list[Data] = []
    ambiguous: set[str] = set()
    count = 0

    def walk(a: Any, b: Any, path: str) -> None:
        nonlocal count
        if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
            for k in sorted(a):
                walk(a[k], b[k], path + "/" + k)
            return
        if isinstance(a, list) and isinstance(b, list):
            if len(a) == len(b):
                for j, (x, y) in enumerate(zip(a, b, strict=True)):
                    if (
                        isinstance(x, dict)
                        and isinstance(y, dict)
                        and any(
                            x.get(k) != y.get(k)
                            for k in ("type", "operand_type", "material", "comment")
                        )
                    ):
                        ambiguous.add(path)
                    walk(x, y, f"{path}/{j}")
                return
            ambiguous.add(path)
        if type(a) in (float, int) and type(b) in (float, int):
            if math.isclose(a, b, abs_tol=absolute, rel_tol=relative):
                return
        elif type(a) is type(b) and a == b:
            return
        count += 1
        if count <= 256:
            changes.append(
                {
                    "path": path,
                    "before": a if isinstance(a, (int, float, bool)) else digest(a),
                    "after": b if isinstance(b, (int, float, bool)) else digest(b),
                }
            )

    walk(left, right, "")
    return {
        "differences": changes,
        "count": count,
        "truncated": count > 256,
        "ambiguous": sorted(ambiguous),
        "alignment": "positional, zero-based; same-type row identity not guaranteed",
        "absTolerance": absolute,
        "relTolerance": relative,
        "performance": "NOT_EVALUATED",
    }


def tolerance_state(table: Data) -> Data:
    # Native blank TDE rows have NaN bounds and an infinite nominal. Preserve
    # distinct sentinels for equality, never reinterpret them as numeric zero.
    for row in table["operands"]:
        for name in ("minimum", "maximum", "nominal"):
            if not math.isfinite(row[name]):
                row[name] = str(row[name])
    return table


def state(s: Any, api: Callable[[], Any]) -> Data:
    def system() -> Any:
        return s

    check(not s.IsProjectDirectory, "project dependencies require an archive")
    mode = str(s.Mode)
    check(mode in ("Sequential", "NonSequential"), "unsupported mode")
    editors = mce_mfe.build_operation_map(system, api)
    result: Data = {
        "mode": mode,
        "configuration": int(s.MCE.CurrentConfiguration),
        "configurations": editors["get_configuration_operands"](),
        "merit": editors["get_merit_function"](include_values=False),
        "tolerances": tolerance_state(OptimizationTolerancingOperations(system, api).tde_summary()),
    }
    if mode == "NonSequential":
        result["objects"] = NSCSubsystem(system, api).summary()
        return result
    settings = SettingsLDEOperations(system, api)
    rows = settings.lde_summary()["surfaces"]
    materials = set()
    for i, row in enumerate(rows):
        native = s.LDE.GetSurfaceAt(i)
        check(str(native.TypeName) == "Standard", "only Standard sequential surfaces supported")
        if i == 0 and math.isinf(row["semi_diameter"]):
            row["semi_diameter"] = str(row["semi_diameter"])
        if not math.isfinite(row["thickness"]):
            row["thickness"] = str(row["thickness"])
        row["coating"] = str(native.Coating or "")
        row["aperture"] = str(native.ApertureData.CurrentType)
        row["transform"] = [
            float(getattr(native.TiltDecenterData, side + term))
            for side in ("BeforeSurface", "AfterSurface")
            for term in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
        ]
        check(
            row["aperture"] == "None" and not any(row["transform"]),
            "explicit apertures or transforms unsupported",
        )
        if row["material"]:
            materials.add(row["material"])
        if 0 < i < len(rows) - 1:
            row["solves"] = settings.get_surface_solves(i)
        radius_cell = row.get("solves", {}).get("solves", {}).get("radius", {})
        if radius_cell.get("value") == math.inf and math.isinf(native.Radius):
            radius_cell["value"] = 1e20
    d = s.SystemData
    result.update(
        surfaces=rows,
        context=coordinates(s),
        materials=sorted(materials),
        aperture=[str(d.Aperture.ApertureType), float(d.Aperture.ApertureValue)],
        temperature=d.Environment.Temperature,
        variables=BoundedOptimization(system, api).get_variables()["variables"],
    )
    return result


@contextmanager
def scratch(source: Any) -> Iterator[Any]:
    copy = source.CopySystem()
    check(copy is not None and copy.SystemID != source.SystemID, "separate scratch system required")
    try:
        yield copy
    finally:
        check(copy.Close(False) is not False, "scratch cleanup failed")


class Snapshots:
    def __init__(self, backend: Any) -> None:
        self.backend = backend
        self.store = Vault(Path(os.environ.get("ZEMAX_MCP_WORKSPACE", "")))
        self.pending: tuple[str, str, float] | None = None
        self.blocked = False

    def source(self) -> Any:
        check(self.backend.ownership == ApplicationOwnership.OWNED, "owned standalone only")
        return self.backend._require_system()

    def capture(self, s: Any) -> Data:
        return dict(json.loads(json.dumps(state(s, self.backend._api), allow_nan=False)))

    def engine(self) -> str:
        return str(self.backend._application.OpticStudioVersion)

    def binding(self, s: Any) -> str:
        return digest(
            [self.engine(), int(s.SystemID), str(s.SystemFile), bool(s.NeedsSave), self.capture(s)]
        )

    def confirm(self, binding: str, token: str | None) -> str | None:
        if token is None:
            nonce = secrets.token_hex(24)
            self.pending = (binding, nonce, time.monotonic() + 300)
            return nonce
        p = self.pending
        self.pending = None
        check(
            p
            and p[0] == binding
            and time.monotonic() < p[2]
            and secrets.compare_digest(p[1], token),
            "stale confirmation; preview again",
        )
        return None

    def load(self, s: Any, path: Path, expected: Data) -> None:
        check(s.LoadFile(str(path), False) and Path(s.SystemFile) == path, "load failed")
        s.MCE.SetCurrentConfiguration(expected["configuration"])
        check(compare(expected, self.capture(s))["count"] == 0, "optical readback mismatch")

    def snapshot(self, *, label: str = "", parent_id: str | None = None) -> Data:
        return self.save_copy(self.source(), label=label, parent_id=parent_id)

    def save_copy(self, s: Any, *, label: str, parent_id: str | None) -> Data:
        check(isinstance(label, str) and len(label) <= 80, "invalid label")
        if parent_id is not None:
            self.store.get(parent_id)
        self.store.reserve()
        before = self.binding(s)
        expected = self.capture(s)
        with TemporaryDirectory(dir=self.store.folder()) as root, scratch(s) as copy:
            path = Path(root) / "lens.zos"
            check(
                copy.SaveAs(str(path)) is not False and Path(copy.SystemFile) == path,
                "scratch save failed",
            )
            data = read(path)
            verify = Path(root) / "verify.zos"
            verify.write_bytes(data)
            self.load(copy, verify, expected)
        check(self.binding(s) == before, "source changed during checkpoint")
        meta = {
            "schemaVersion": "1.0",
            "label": label,
            "parentId": parent_id,
            "created": datetime.now(UTC).isoformat(),
            "engine": self.engine(),
            "kind": "lens-only",
            "nonce": secrets.token_hex(16),
            "dependencies": {
                "materials": expected.get("materials", []),
                "externalFiles": "not bundled or verified",
            },
            "state": expected,
        }
        key = self.store.publish(meta, data)
        return {
            "snapshotId": key,
            "sha256": sha(data),
            **{k: v for k, v in meta.items() if k not in ("nonce", "state")},
        }

    def diff(
        self,
        *,
        left_id: str,
        right_id: str | None = None,
        abs_tolerance: float = 1e-9,
        rel_tolerance: float = 1e-10,
    ) -> Data:
        s = self.source()
        a = self.store.get(left_id)[0]
        b = self.store.get(right_id)[0]["state"] if right_id is not None else self.capture(s)
        return compare(a["state"], b, abs_tolerance, rel_tolerance)

    def restore(
        self, *, snapshot_id: str, confirmation: str | None = None, apply: bool = False
    ) -> Data:
        s = self.source()
        meta, data = self.store.get(snapshot_id)
        expected = meta["state"]
        before = self.binding(s)
        check(
            str(s.Mode) == expected["mode"] == "Sequential" and self.engine() == meta["engine"],
            "requires matching sequential engine",
        )
        check(
            type(apply) is bool and apply == (confirmation is not None),
            "apply requires preview confirmation",
        )
        token = self.confirm(digest(["restore", before, snapshot_id]), confirmation)
        if token:
            return {
                "preview": True,
                "confirmation": token,
                "snapshotId": snapshot_id,
                "diff": self.diff(left_id=snapshot_id),
                "dependencies": meta["dependencies"],
            }
        check(
            len(list(self.store.folder().glob("work-*"))) <= 62,
            "working folder limit; disconnect and archive inactive working copies",
        )
        recovery = self.snapshot(label="pre-restore")["snapshotId"]
        old, backup = self.store.get(recovery)
        target_path = self.store.working(data)
        backup_path = self.store.working(backup)
        with scratch(s) as test:
            self.load(test, target_path, expected)
        check(
            self.binding(s) == before and read(target_path) == data and read(backup_path) == backup,
            "state changed before restore",
        )
        self.backend._bounded.reset()
        self.backend._handles.clear()
        self.blocked = True
        try:
            self.load(s, target_path, expected)
        except Exception:
            try:
                check(read(backup_path) == backup, "invalid recovery data")
                self.load(s, backup_path, old["state"])
            except Exception:
                raise BackendError(
                    "restore",
                    "Mutations locked. Disconnect without saving. Recover lens.zos "
                    f"from verified checkpoint {recovery} in a new standalone session.",
                ) from None
            self.blocked = False
            raise BackendError(
                "restore",
                f"Apply failed; recovered optical state on working copy. Recovery ID {recovery}",
            ) from None
        self.blocked = False
        return {
            "preview": False,
            "restored": snapshot_id,
            "recoveryId": recovery,
            "workingCopy": target_path.parent.name,
            "verified": True,
        }

    def cleanup(
        self,
        *,
        snapshot_id: str | None = None,
        confirmation: str | None = None,
        apply: bool = False,
    ) -> Data:
        self.source()
        ids = self.store.ids()
        check(
            type(apply) is bool and apply == (confirmation is not None),
            "apply requires confirmation",
        )
        if snapshot_id is None:
            check(not apply, "select one ID")
            return {"ids": ids, "limit": MAX_COUNT, "preview": True}
        self.store.get(snapshot_id)
        token = self.confirm(digest(["delete", snapshot_id, ids]), confirmation)
        if token:
            return {"preview": True, "snapshotId": snapshot_id, "confirmation": token}
        self.store.get(snapshot_id)
        self.store.path(snapshot_id).unlink()
        return {"deleted": snapshot_id}
