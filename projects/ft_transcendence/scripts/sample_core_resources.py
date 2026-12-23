"""Sample Docker resource use for one CF-12 workload window without starting any workloads."""

import argparse
import json
import math
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path


def memory_bytes(usage):
    value, unit = re.fullmatch(r"([\d.]+)\s*(B|[KMGT]iB)", usage.split("/")[0].strip()).groups()
    return round(float(value) * 1024 ** ("B", "KiB", "MiB", "GiB", "TiB").index(unit))


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def summarize(samples):
    if not samples:
        raise ValueError("The measurement window contains no Docker stats samples")
    per_service = {}
    for role in samples[0]["services"]:
        rows = [sample["services"][role] for sample in samples]
        per_service[role] = {
            "mean_cpu_percent": sum(row["cpu_percent"] for row in rows) / len(rows),
            "peak_cpu_percent": max(row["cpu_percent"] for row in rows),
            "peak_memory_bytes": max(row["memory_bytes"] for row in rows),
        }
    services = [sample["services"] for sample in samples]
    return {
        "per_service": per_service,
        "peak_sampled_core_bytes": max(row["api"]["memory_bytes"] + row["worker"]["memory_bytes"] for row in services),
        "peak_sampled_total_bytes": max(sum(item["memory_bytes"] for item in row.values()) for row in services),
    }


def collect(names, duration, interval):
    identities = {}
    for role, name in names.items():
        container, image, running = docker("inspect", "--type", "container", "--format",
                                            "{{.Id}} {{.Image}} {{.State.Running}}", name).split()
        if running != "true":
            raise ValueError(f"The {role} container must be running")
        identities[role] = {"id": container, "image": image}
    by_id = {item["id"]: role for role, item in identities.items()}
    if len(by_id) != len(names):
        raise ValueError("Use a distinct container for the API, worker and PostgreSQL")
    samples = []
    start = time.monotonic()
    while True:
        started_at = datetime.now(UTC).isoformat()
        raw = docker("stats", "--no-stream", "--no-trunc", "--format", "{{json .}}", *by_id)
        usage = {}
        for line in raw.splitlines():
            row = json.loads(line)
            role = by_id[row["ID"]]
            usage[role] = {"cpu_percent": float(row["CPUPerc"].removesuffix("%")),
                           "memory_bytes": memory_bytes(row["MemUsage"])}
        if usage.keys() != names.keys():
            raise RuntimeError("Incomplete Docker stats sample")
        samples.append({"started_at": started_at, "time": datetime.now(UTC).isoformat(), "services": usage})
        remaining = duration - (time.monotonic() - start)
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
    for item in identities.values():
        if docker("inspect", "--format", "{{.State.Running}}", item["id"]) != "true":
            raise RuntimeError("A measured container stopped")
    return {"containers": identities, "samples": samples, **summarize(samples)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True,
                        choices=["idle", "index", "embedding", "index-embedding", "rag", "drift", "concurrent"])
    for name in ("api", "worker", "postgres", "provider", "generation-model", "embedding-model", "commit"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--host", help="Measured Docker host identity and hardware specification")
    parser.add_argument("--dataset", help="Dataset snapshot used by this run")
    parser.add_argument("--requests", type=int, help="Number of requests scheduled for this run")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if any(not math.isfinite(v) or v <= 0 for v in (args.seconds, args.interval)):
        parser.error("Sampling duration and interval must be finite and positive")
    if args.requests is not None and args.requests < 0:
        parser.error("Request count must be nonnegative")
    report = collect({role: getattr(args, role) for role in ("api", "worker", "postgres")},
                     args.seconds, args.interval)
    for key in ("case", "provider", "generation_model", "embedding_model", "commit",
                "host", "dataset", "requests", "seconds", "interval"):
        report[key] = getattr(args, key)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
