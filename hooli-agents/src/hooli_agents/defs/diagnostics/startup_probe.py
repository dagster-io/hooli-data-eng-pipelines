import os
import sys
import time

import dagster as dg

import hooli_agents

MODULE_T = time.time()  # when definitions loading reached this file


def _process_start() -> float | None:
    try:
        with open("/proc/self/stat") as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/uptime") as f:
            uptime = float(f.read().split()[0])
        return time.time() - uptime + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip().replace("\n", "; ")
    except OSError:
        return None


@dg.asset(group_name="diagnostics", description="Reports where this process's startup time went.")
def startup_probe(context: dg.AssetExecutionContext) -> dg.MaterializeResult:
    now = time.time()
    start = _process_start()
    metadata = {
        "process_start_epoch": start,
        "package_import_epoch": hooli_agents.BOOT_T0,
        "defs_reached_probe_epoch": MODULE_T,
        "step_start_epoch": now,
        "python_start_to_package_import_s": hooli_agents.BOOT_T0 - start if start else None,
        "package_import_to_probe_s": MODULE_T - hooli_agents.BOOT_T0,
        "probe_to_step_s": now - MODULE_T,
        "library_json_flag": os.environ.get("DAGSTER_COMMUNITY_COMPONENTS_SKIP_LIBRARY_JSON"),
        "community_modules_imported": sum(1 for m in sys.modules if m.startswith("dagster_community_components")),
        "modules_imported": len(sys.modules),
        "python_version": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "cgroup_cpu_max": _read("/sys/fs/cgroup/cpu.max"),
        "cgroup_cpu_stat": _read("/sys/fs/cgroup/cpu.stat"),
        "loadavg": _read("/proc/loadavg"),
    }
    context.log.info({k: v for k, v in metadata.items() if v is not None})
    return dg.MaterializeResult(metadata={k: v for k, v in metadata.items() if v is not None})
