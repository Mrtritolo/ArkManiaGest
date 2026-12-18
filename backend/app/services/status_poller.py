"""
services/status_poller.py -- Keep the instance status column in step with
the hosts.

The ``status`` column used to change only when the panel itself acted on an
instance or an operator pressed Refresh.  A server that came back on its own
(host reboot, Docker restart policy after a crash, Windows service recovery,
POK-manager run by hand) stayed "stopped" in the panel while players were on
it, and the native memory watchdog, which only samples "running" rows,
ignored it.

Every pass opens one SSH session per active machine, probes all its active
instances in one command with the same probes Refresh uses, and writes only
the rows whose status changed.  No audit row is written: the action log is
for things somebody did, and a status read every two minutes would bury them.

Started from the FastAPI lifespan alongside the retention job.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List

log = logging.getLogger("arkmaniagest.status_poller")

_POLL_INTERVAL_S = 120

# A lifecycle action is running and will write its own outcome.
_TRANSITIONAL = {"starting", "stopping", "updating"}


def _parse(stdout: str) -> Dict[int, str]:
    """Turn ``<instance id>=<state>`` lines into a mapping."""
    out: Dict[int, str] = {}
    for line in (stdout or "").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.isdigit():
            out[int(key)] = value
    return out


def _probe_command(instances: List[dict], native: bool) -> str:
    """One command that prints ``<instance id>=<state>`` per instance."""
    from app.ssh import windows_native as win
    from app.ssh.pok_executor import _docker_ps_status_command

    parts = []
    for inst in instances:
        if native:
            service = inst.get("service_name") or win.service_name_for(inst["name"])
            parts.append(
                f"$r = & {{ {win.status_cmd(service)} }}; "
                f"Write-Output ('{inst['id']}=' + $r)"
            )
        else:
            # A failed probe prints nothing on stdout: "error" maps to no change.
            parts.append(
                f"printf '%s=' {inst['id']}; "
                f"( {_docker_ps_status_command(inst['container_name'])} ) "
                f"2>/dev/null || echo error"
            )
    return "; ".join(parts)


async def _poll_machine(session, machine: dict) -> None:
    from app.core.store import get_all_instances_async, set_instance_status_async
    from app.ssh.platform import PlatformAdapter
    from app.ssh.pok_executor import (
        _run_remote_sync, map_probe_state, native_restart_pending,
    )

    adapter = PlatformAdapter.from_machine(machine)
    instances = [
        i for i in await get_all_instances_async(
            session, machine_id=machine["id"], active_only=True)
        if i.get("status") not in _TRANSITIONAL
        and (adapter.is_native or i.get("container_name"))
    ]
    if not instances:
        return

    command = adapter.wrap_shell(_probe_command(instances, adapter.is_native))
    stdout, stderr, rc = await asyncio.to_thread(_run_remote_sync, machine, command)
    states = _parse(stdout)
    if not states:
        log.warning("Status poll failed on %s: %s", machine["name"], stderr or rc)
        return

    changed = 0
    for inst in instances:
        new_status = map_probe_state(states.get(inst["id"], ""))
        if not new_status or new_status == inst.get("status"):
            continue
        if native_restart_pending(inst["id"]):
            continue
        await set_instance_status_async(
            session, inst["id"], new_status, only_if=inst.get("status"),
        )
        changed += 1
        log.info("Status poll: %s on %s is now %s (was %s)",
                 inst["name"], machine["name"], new_status, inst.get("status"))
    if changed:
        await session.commit()


async def run_once() -> None:
    """One pass over every active machine."""
    from app.core.store import get_all_machines_async
    from app.db import session as db_session

    if db_session._async_session is None:
        return

    async with db_session._async_session() as session:
        try:
            machines = await get_all_machines_async(session, active_only=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("Status poll could not list machines: %s", exc)
            return
        for machine in machines:
            try:
                await _poll_machine(session, machine)
            except Exception as exc:  # noqa: BLE001
                log.warning("Status poll failed on %s: %s", machine["name"], exc)
                await session.rollback()


async def status_poll_loop() -> None:
    """Polling loop; cancelled on application shutdown."""
    while True:
        await run_once()
        await asyncio.sleep(_POLL_INTERVAL_S)
