"""Archil compute and storage for the three bundled fixtures."""

from dataclasses import dataclass
import json
import os
from pathlib import Path, PurePosixPath
import shlex
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from .backend import Checkpoint, Execution, FileChange, Sample, Search, Volume, compare_file_contents
from .fixture_runner import ATTEMPT_RECORD
from .fixtures import fixture_attempts

CONTROL_HOSTS = {
    "aws-us-east-1": "control.green.us-east-1.aws.prod.archil.com",
    "aws-us-west-2": "control.green.us-west-2.aws.prod.archil.com",
    "aws-eu-west-1": "control.green.eu-west-1.aws.prod.archil.com",
}
MOUNT_PATH = "/mnt/archil"
GUEST_IMAGE = "python:3.13"
STOPPED_STATES = {"stopped", "exited", "failed"}


class ControlError(RuntimeError):
    def __init__(self, method: str, path: str, status: int, code: str | None):
        self.status = status
        self.code = code
        detail = f" ({code})" if code else ""
        super().__init__(f"Archil {method} {path} returned HTTP {status}{detail}.")


class NetworkPlanRequiredError(RuntimeError):
    """Archil refused the egress policy required for execution."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ControlPlane:
    """Use the documented regional HTTPS API and top-level response envelope."""

    def __init__(self, region: str, api_key: str, *, opener=None):
        if region not in CONTROL_HOSTS:
            raise ValueError("ARCHIL_REGION must be a public Archil AWS region for compute.")
        self._url = f"https://{CONTROL_HOSTS[region]}"
        self._api_key = api_key
        self._opener = opener if opener is not None else build_opener(_NoRedirect())

    def request(self, method: str, path: str, body: dict | None = None, *,
                expected: tuple[int, ...] = (200,), timeout: int = 30) -> dict:
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        request = Request(self._url + path, data=payload, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                status = response.status
                if status not in expected:
                    raise ControlError(method, path, status, None)
                if status == 204:
                    return {}
                envelope = _json_object(response.read())
        except HTTPError as error:
            with error:
                details = _json_object(error.read())
            code = details.get("code")
            raise ControlError(method, path, error.code, code if isinstance(code, str) else None) from error
        except (URLError, TimeoutError) as error:
            raise RuntimeError(f"Archil {method} {path} did not return a response.") from error

        if envelope.get("success") is not True:
            raise NotImplementedError(f"Unknown Archil success response for {method} {path}.")
        data = envelope.get("data", {})
        if not isinstance(data, dict):
            raise NotImplementedError(f"Unknown Archil data format for {method} {path}.")
        return data


@dataclass
class _Sandbox:
    path: str
    stopped: bool = False


class ArchilBackend:
    def __init__(self, name: str, control: ControlPlane, sdk: Any):
        if name not in {"archil-exec", "archil-sandbox"}:
            raise ValueError("Choose an Archil backend.")
        self.name = name
        self._control = control
        self._sdk = sdk
        self._disks: dict[Volume, Any] = {}
        self._sandboxes: dict[Volume, _Sandbox] = {}
        self._snapshots: dict[Checkpoint, dict[str, bytes]] = {}

    @classmethod
    def from_environment(cls, name: str) -> "ArchilBackend":
        api_key = os.environ.get("ARCHIL_API_KEY")
        region = os.environ.get("ARCHIL_REGION")
        if not api_key or not region:
            raise ValueError("Set ARCHIL_API_KEY and ARCHIL_REGION for the Archil backend.")
        control = ControlPlane(region, api_key)
        try:
            import archil
        except ImportError as error:
            raise RuntimeError("Install the Archil extra with python3 -m pip install '.[archil]'.") from error
        return cls(name, control, archil)

    def create_disk(self, name: str) -> Volume:
        data = self._control.request(
            "POST", "/api/disks", {"name": f"{name}-{uuid4().hex}"}, expected=(200, 201)
        )
        return Volume(_required_text(data, "diskId"))

    def work_volume(self, disk: Volume) -> Volume:
        # Each audit already has its own disk.
        return disk

    def branch(self, source: Checkpoint, name: str) -> Volume:
        raise NotImplementedError("Unknown SDK or HTTP contract for creating an Archil disk branch.")

    def _disk(self, volume: Volume) -> Any:
        if volume.branch is not None:
            raise NotImplementedError("Unknown Archil object API contract for branch volumes.")
        if volume not in self._disks:
            self._disks[volume] = self._sdk.get_disk(volume.disk_id)
        return self._disks[volume]

    def write_file(self, volume: Volume, key: str, content: bytes) -> None:
        self._disk(volume).put_object(_home_key(key), content, content_type="application/octet-stream")

    def read_file(self, volume: Volume, key: str) -> bytes:
        return self._disk(volume).get_object(_home_key(key))

    def checkpoint(self, volume: Volume, name: str) -> Checkpoint:
        # Capture bytes from the idle audit disk with the object API.
        point = Checkpoint(volume, name)
        if point in self._snapshots:
            raise ValueError(f"Snapshot already exists: {name}")
        disk = self._disk(volume)
        files = {}
        for page in disk.list_objects_pages("home/", recursive=True):
            for obj in page.objects:
                if not obj.key.endswith("/"):
                    key = _home_key(obj.key)
                    files[key] = disk.get_object(key)
        self._snapshots[point] = files
        return point

    def diff(self, before: Checkpoint, after: Checkpoint) -> list[FileChange]:
        if before.volume != after.volume:
            raise ValueError("Both snapshots must belong to the same disk volume.")
        return compare_file_contents(self._snapshots[before], self._snapshots[after])

    def search_checkpoint(self, point: Checkpoint, directory: str, literal: str) -> Search:
        prefix = _home_key(directory) + "/"
        needle = literal.encode()
        matches = [
            key for key, content in self._snapshots[point].items()
            if key.startswith(prefix) and needle in content
        ]
        return Search(sorted(matches), "completed")

    def execute(self, volume: Volume, sample: Sample) -> Execution:
        if volume.branch is not None:
            raise NotImplementedError("Unknown Archil execution contract for branch volumes.")
        if not isinstance(sample, Sample):
            raise ValueError("Choose a bundled fixture.")
        runner = Path(__file__).with_name("fixture_runner.py").read_text(encoding="utf-8")
        command = shlex.join(["python3", "-I", "-c", runner, sample.value])
        if self.name == "archil-exec":
            return self._exec_on_disk(volume, command, sample)
        return self._exec_in_sandbox(volume, command, sample)

    def _exec_on_disk(self, volume: Volume, command: str, sample: Sample) -> Execution:
        path = _disk_path(volume) + "/exec"
        try:
            data = self._control.request("POST", path, {
                "command": command,
                "baseImage": GUEST_IMAGE,
                "network": {"egress": {"default": "deny", "allow": []}},
            }, timeout=360)
        except ControlError as error:
            if (error.status, error.code) == (403, "network_plan_required"):
                raise NetworkPlanRequiredError(
                    "Archil HTTP 403 (network_plan_required). The fixture did not run. "
                    "Use archil-sandbox for the Free plan."
                ) from error
            raise
        return _execution(sample, data.get("exitCode"), data.get("stdout"), data.get("stderr"))

    def _exec_in_sandbox(self, volume: Volume, command: str, sample: Sample) -> Execution:
        data = self._control.request("POST", "/api/sandboxes", {
            "name": f"pkg-detonate-{uuid4().hex}",
            "base_image": GUEST_IMAGE,
            "max_ttl_seconds": 300,
            "mounts": [{"disk_id": volume.disk_id, "path": MOUNT_PATH}],
        }, expected=(202,))
        sandbox_id = _required_text(data, "sandbox_id")
        sandbox = _Sandbox(f"/api/sandboxes/{quote(sandbox_id, safe='')}")
        self._sandboxes[volume] = sandbox
        self._wait_for_state(sandbox, data, {"running"}, {"pending"})
        network = self._control.request("GET", sandbox.path + "/network")
        egress = network.get("egress")
        if egress is not None and (
            not isinstance(egress, dict) or egress.get("default") not in ("allow", "deny")
        ):
            raise NotImplementedError("Unknown Archil sandbox egress policy format.")
        if egress is None or egress["default"] != "deny":
            raise RuntimeError("The sandbox has no default-deny egress policy. The fixture did not run.")

        handle = self._sdk.get_sandbox(sandbox_id)
        result = handle.exec(command, cwd=MOUNT_PATH, timeout_seconds=60)
        self._stop_sandbox(sandbox)
        return _execution(sample, result.exit_code, result.stdout, result.stderr)

    def _wait_for_state(self, sandbox: _Sandbox, data: dict,
                        target: set[str], transitional: set[str]) -> None:
        deadline = monotonic() + 60
        while (status := _required_text(data, "status")) in transitional:
            if monotonic() >= deadline:
                raise RuntimeError(f"Archil {sandbox.path} timed out in state {status}.")
            sleep(1)
            data = self._control.request("GET", sandbox.path)
        if status not in target:
            raise RuntimeError(f"Archil {sandbox.path} reached state {status}.")

    def _stop_sandbox(self, sandbox: _Sandbox) -> None:
        if not sandbox.stopped:
            data = self._control.request("POST", sandbox.path + "/stop", expected=(200, 202))
            self._wait_for_state(sandbox, data, STOPPED_STATES, {"pending", "running", "stopping"})
            sandbox.stopped = True

    def delete_disk(self, disk: Volume) -> None:
        if disk.branch is not None:
            raise ValueError("Delete the dedicated disk by its root volume.")
        errors = []
        sandbox = self._sandboxes.get(disk)
        if sandbox is not None:
            try:
                self._stop_sandbox(sandbox)
            except Exception as error:
                errors.append(error)
            try:
                _delete(self._control, sandbox.path, (204,))
                del self._sandboxes[disk]
            except Exception as error:
                errors.append(error)
        try:
            _delete(self._control, _disk_path(disk), (200,))
            self._disks.pop(disk, None)
            self._snapshots = {point: files for point, files in self._snapshots.items()
                               if point.volume != disk}
        except Exception as error:
            errors.append(error)
        if errors:
            raise RuntimeError(" ".join(map(str, errors))) from errors[0]


def _delete(control: ControlPlane, path: str, expected: tuple[int, ...]) -> None:
    try:
        control.request("DELETE", path, expected=expected)
    except ControlError as error:
        if error.status != 404:
            raise


def _execution(sample: Sample, exit_code: int, stdout: str, stderr: str) -> Execution:
    if type(exit_code) is not int or not isinstance(stdout, str) or not isinstance(stderr, str):
        raise NotImplementedError("Unknown Archil command result format.")
    recorded = sample is Sample.COPY_CANARY and ATTEMPT_RECORD in stdout.splitlines()
    return Execution(exit_code, stdout, stderr, fixture_attempts(recorded))


def _disk_path(volume: Volume) -> str:
    return f"/api/disks/{quote(volume.disk_id, safe='')}"


def _home_key(key: str) -> str:
    path = PurePosixPath(key)
    if path.parts[:1] != ("home",) or ".." in path.parts or path.as_posix() != key:
        raise ValueError("A file key must stay inside the synthetic home/ tree.")
    return key


def _required_text(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise NotImplementedError(f"Unknown Archil response format for {key}.")
    return value


def _json_object(content: bytes) -> dict:
    try:
        value = json.loads(content)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
