"""Opt-in real CAM++/BSRNN device soak. No recordings or model redistribution."""

import argparse
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, perf_counter, sleep

import numpy as np
import psutil

from obliviousmic.devices import DeviceHost
from obliviousmic.storage import digest_file
from obliviousmic.web.service import WebService


class Timings:
    """Fixed-memory log histogram; quantiles are approximate, total/max are exact."""

    def __init__(self):
        self.bounds = np.geomspace(1e-6, 60, 384)
        self.bins = np.zeros(len(self.bounds) + 1, np.int64)
        self.count = 0
        self.total = self.maximum = 0.0

    def add(self, seconds):
        self.bins[np.searchsorted(self.bounds, seconds)] += 1
        self.count += 1
        self.total += seconds
        self.maximum = max(self.maximum, seconds)

    def report(self):
        cumulative = np.cumsum(self.bins)
        quantiles = {}
        for label, q in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99)):
            index = int(np.searchsorted(cumulative, max(1, self.count * q)))
            quantiles[label] = float(self.bounds[min(index, len(self.bounds) - 1)]) * 1000
        return {
            "calls": self.count,
            "total_seconds": self.total,
            "max_ms": self.maximum * 1000,
            "quantiles_ms_approx": quantiles if self.count else {},
        }


def fingerprint(root):
    return {
        str(path.relative_to(root)): digest_file(path)
        for directory in ("assets", "profiles", "plugins-data")
        for path in (root / directory).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def copy_private_workspace(source, target):
    source, target = source.resolve(), target.resolve()
    if source == target or source in target.parents or target in source.parents or target.exists():
        raise ValueError("work root must be a new, separate directory")
    target.mkdir(parents=True)
    for directory in ("assets", "profiles", "plugins-data"):
        shutil.copytree(
            source / directory,
            target / directory,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.pyc",
            ),
        )
    (target / "state").mkdir()
    for name in ("active_workspace.json", "module-resources.json"):
        path = source / "state" / name
        if path.exists():
            shutil.copy2(path, target / "state" / name)


def cpu_load(until):
    # Separate Python processes provide actual CPU contention despite the GIL.
    value = 1
    while monotonic() < until:
        end = min(until, monotonic() + 0.08)
        while monotonic() < end:
            for _ in range(1000):
                value = (value * 1664525 + 1013904223) & 0xFFFFFFFF
        sleep(0.02)


def prepare_load(workers):
    # Prepare outside live audio: spawning/importing Python from the graph's
    # own process would contaminate the pressure transition with host-side work.
    code = "from time import monotonic,sleep\nimport sys\n" + inspect.getsource(cpu_load)
    code += "\nprint('READY',flush=True)\ncpu_load(float(sys.stdin.readline()))\n"
    interpreter = getattr(sys, "_base_executable", sys.executable)
    if os.name == "nt":
        interpreter = str(Path(sys.base_prefix) / "python.exe")
    environment = os.environ.copy()
    environment.pop("__PYVENV_LAUNCHER__", None)
    children = []
    readers = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="soak-load-ready")
    try:
        for _ in range(workers):
            children.append(
                subprocess.Popen(
                    [interpreter, "-B", "-c", code],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=environment,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            )
        ready = [readers.submit(child.stdout.readline) for child in children]
        deadline = monotonic() + 30
        for response in ready:
            if response.result(timeout=max(0.01, deadline - monotonic())).strip() != b"READY":
                raise RuntimeError("load worker did not become ready")
        return children
    except BaseException:
        stop_load(children)
        raise
    finally:
        readers.shutdown(wait=True, cancel_futures=True)


def activate_load(children, seconds):
    command = (str(monotonic() + seconds) + "\n").encode()
    for child in children:
        if child.poll() is not None:
            raise RuntimeError("prepared load worker exited before activation")
        child.stdin.write(command)
        child.stdin.flush()
        child.stdin.close()


def stop_load(children):
    for child in children:
        descendants = []
        if child.poll() is None:
            try:
                descendants = psutil.Process(child.pid).children(recursive=True)
            except psutil.NoSuchProcess:
                pass
            for process in reversed(descendants):
                try:
                    process.terminate()
                except psutil.NoSuchProcess:
                    pass
            child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)
        _, alive = psutil.wait_procs(descendants, timeout=3)
        for process in alive:
            process.kill()
        for pipe in (child.stdin, child.stdout):
            if pipe and not pipe.closed:
                pipe.close()


def save_report(path, snapshot):
    temporary = path.with_suffix(".partial")
    temporary.write_text(json.dumps(snapshot, indent=2, allow_nan=False) + "\n", "utf-8")
    # Windows readers/antivirus can briefly hold the old report without delete
    # sharing. Keep the valid old report and retry only this transient error.
    for attempt in range(40):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 39:
                raise
            sleep(0.05)


def run(args):
    source = args.source_root.resolve()
    if source == args.output.resolve() or source in args.output.resolve().parents:
        raise ValueError("report must not be written into the source workspace")
    before = fingerprint(source)
    copy_private_workspace(source, args.work_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    process = psutil.Process()
    thread_baseline = threading.active_count()
    service = host = original_output = None
    children = []
    observations = []
    counters = {
        "cam_inferences": 0,
        "bsrnn_inferences": 0,
        "input_frames": 0,
        "output_frames": 0,
        "nonzero_output_frames": 0,
        "pts_gaps": 0,
        "epochs": 0,
        "nonfinite": 0,
    }
    timings = {key: Timings() for key in ("process", "cam", "bsrnn")}
    expected = token = None
    result = {
        "state": "preparing",
        "requested_seconds": args.seconds,
        "input": "microphone plus generated two-tone coverage signal",
        "output": "device callbacks drain real output then overwrite with silence",
        "load_workers": args.load_workers,
        "load_seconds": args.load_seconds,
    }

    def save():
        snapshot = {
            **result,
            "counters": dict(counters),
            "observations": observations,
            "timings": {key: value.report() for key, value in timings.items()},
        }
        save_report(args.output, snapshot)

    def outputs(packets):
        nonlocal token, expected
        for packet in packets:
            current = (packet.stream_id, packet.epoch_id)
            if token != current:
                token, expected = current, packet.media_start
                counters["epochs"] += 1
            if packet.media_start != expected:
                counters["pts_gaps"] += 1
            expected = packet.media_end
            counters["output_frames"] += packet.frames
            counters["nonzero_output_frames"] += int(
                np.count_nonzero(np.any(packet.samples != 0, axis=1))
            )
            if not np.isfinite(packet.samples).all():
                counters["nonfinite"] += 1
                raise ValueError("nonfinite model output")

    try:
        service = WebService(args.work_root)
        if service.startup_errors:
            raise RuntimeError("isolated module restore failed")
        graph = json.loads(args.graph.read_text("utf-8"))
        graph = service.setup.graph(graph, service.active_profile)
        host = DeviceHost(service.manager)
        service.devices = host
        host.configure(
            {
                "input_device": args.input_device,
                "output_device": args.output_device,
                "sample_rate": 48000,
                "output_sample_rate": 48000,
                "channels": 1,
                "output_channels": 1,
            }
        )
        graph["revision"] = service.manager.revision + 1
        tx = service.manager.stage(graph, expected_revision=service.manager.revision)
        if tx.state != "READY":
            raise RuntimeError("real-model graph did not prepare")
        service.manager.request_commit(tx.id, idle=True)
        if tx.state != "COMMITTED":
            raise RuntimeError("real-model graph did not commit")
        runtime = service.manager.active
        cam = runtime.adapters["identity"]._module
        bs = runtime.adapters["separation"]._module
        if getattr(cam, "factory", None) or getattr(bs, "factory", None):
            raise ValueError("test doubles are not permitted in real-model soak")

        def observe_call(target, method, counter, timing):
            original = getattr(target, method)

            def call(*a, **kw):
                started = perf_counter()
                answer = original(*a, **kw)
                counters[counter] += 1
                timings[timing].add(perf_counter() - started)
                return answer

            setattr(target, method, call)

        observe_call(cam.processor.embedder, "embed", "cam_inferences", "cam")
        observe_call(bs.processor._backend, "separate_frames", "bsrnn_inferences", "bsrnn")
        original_process = service.manager.process

        def observe_packet(packet):
            # Ensure quiet rooms still exercise both genuine neural models.
            t = float(packet.media_start) + np.arange(packet.frames) / packet.format.sample_rate
            signal = 0.03 * np.sin(2 * np.pi * 170 * t) + 0.02 * np.sin(2 * np.pi * 311 * t)
            mixed = packet.with_samples(np.clip(packet.samples + signal[:, None], -1, 1))
            started = perf_counter()
            answer = original_process(mixed)
            timings["process"].add(perf_counter() - started)
            counters["input_frames"] += packet.frames
            outputs(answer)
            return answer

        service.manager.process = observe_packet
        original_output = host.backend.OutputStream

        def silent_output(**options):
            callback = options["callback"]

            def silence(data, frames, clock, status):
                callback(data, frames, clock, status)
                data.fill(0)

            options["callback"] = silence
            return original_output(**options)

        host.backend.OutputStream = silent_output
        result.update(
            state="starting",
            modules={
                key: {
                    "version": runtime.adapters[key].manifest.document["module_version"],
                    "engine": runtime.adapters[key].settings["engine"],
                    "device": runtime.adapters[key].settings["device"],
                    "threads": runtime.adapters[key].settings["threads"],
                }
                for key in ("identity", "separation")
            },
        )
        save()
        print(json.dumps({"stage": "device_start", "models": result["modules"]}), flush=True)
        if args.load_seconds:
            children = prepare_load(args.load_workers)
            print(json.dumps({"stage": "load_workers_ready", "workers": len(children)}), flush=True)
        host.start()
        started = monotonic()
        result["state"] = "running"
        process.cpu_percent()
        psutil.cpu_percent()
        sample_at = started
        load_started = False
        recovery_at = started + min(args.seconds * 0.75, 1200 + args.load_seconds)
        load_at = recovery_at - args.load_seconds
        while monotonic() - started < args.seconds:
            now = monotonic()
            if args.load_seconds and not load_started and now >= load_at:
                activate_load(children, recovery_at - now)
                load_started = True
                print(json.dumps({"stage": "cpu_pressure", "workers": len(children)}), flush=True)
            if children and now >= recovery_at:
                stop_load(children)
                children = []
                print(json.dumps({"stage": "recovery"}), flush=True)
            if children and now < recovery_at - 1 and any(c.poll() is not None for c in children):
                raise RuntimeError("prepared/active CPU worker exited before its deadline")
            if host.state != "running" or runtime.state != "running":
                raise RuntimeError("device or real-model graph left running state")
            if service.manager.active is not runtime:
                raise RuntimeError("real model graph was replaced by safe/rollback graph")
            if now >= sample_at:
                report = runtime.report()
                memory = process.memory_info()
                observation = {
                    "seconds": round(now - started, 3),
                    "phase": "stress"
                    if load_started and children
                    else "recovery"
                    if load_started
                    else "baseline",
                    "rss_bytes": memory.rss,
                    "private_bytes": getattr(memory, "private", memory.rss),
                    "process_cpu_percent": process.cpu_percent(),
                    "system_cpu_percent": psutil.cpu_percent(),
                    "python_threads": threading.active_count(),
                    "os_threads": process.num_threads(),
                    "load_processes": len(children) if load_started else 0,
                    "prepared_load_processes": len(children) if not load_started else 0,
                    "devices": host.report(),
                    "runtime": {
                        key: report[key]
                        for key in ("state", "input_frames", "output_frames", "nodes")
                    },
                    "inferences": {
                        key: counters[key] for key in ("cam_inferences", "bsrnn_inferences")
                    },
                }
                observations.append(observation)
                result["elapsed_seconds"] = observation["seconds"]
                save()
                print(
                    json.dumps(
                        {
                            key: observation[key]
                            for key in (
                                "seconds",
                                "phase",
                                "rss_bytes",
                                "system_cpu_percent",
                                "inferences",
                            )
                        }
                    ),
                    flush=True,
                )
                sample_at += args.sample_seconds
            sleep(0.2)
        print(json.dumps({"stage": "stopping_devices"}), flush=True)
        host.stop()
        print(json.dumps({"stage": "flushing_graph"}), flush=True)
        outputs(runtime.flush())
        result.update(
            state="completed",
            elapsed_seconds=monotonic() - started,
            device_final=host.report(),
            runtime_final=runtime.report(),
        )
        if counters["cam_inferences"] == 0 or counters["bsrnn_inferences"] == 0:
            raise ValueError("real inference was not exercised")
        if counters["pts_gaps"] or counters["nonfinite"]:
            raise ValueError("output continuity/finite check failed")
        result["frames_equal_at_eos"] = counters["input_frames"] == counters["output_frames"]
        result["baseline_threads"] = thread_baseline
    except BaseException as error:
        result.update(state="failed", error_type=type(error).__name__, error=str(error))
        if host:
            result["device_final"] = host.report()
        if service:
            result["manager_events"] = list(service.manager.events)
        raise
    finally:
        stop_load(children)
        if host:
            host.stop()
        try:
            if service:
                print(json.dumps({"stage": "closing_service"}), flush=True)
                service.close()
        finally:
            if original_output is not None:
                host.backend.OutputStream = original_output
        until = monotonic() + 5
        while threading.active_count() > thread_baseline and monotonic() < until:
            sleep(0.1)
        result.update(
            threads_after=threading.active_count(),
            children_after=len(process.children(recursive=True)),
            source_workspace_unchanged=fingerprint(source) == before,
            thread_names_after=[
                {"name": thread.name, "type": type(thread).__name__}
                for thread in threading.enumerate()
            ],
        )
        save()
        print(
            json.dumps(
                {
                    key: result[key]
                    for key in (
                        "state",
                        "threads_after",
                        "children_after",
                        "source_workspace_unchanged",
                    )
                }
            ),
            flush=True,
        )


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--_load-worker":
        cpu_load(float(sys.argv[2]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--work-root", required=True, type=Path)
    parser.add_argument(
        "--graph", type=Path, default=Path("examples/private_dag_openvino_cpu.json")
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--input-device", required=True, type=int)
    parser.add_argument("--output-device", required=True, type=int)
    parser.add_argument("--seconds", type=int, default=3600)
    parser.add_argument("--load-seconds", type=int, default=900)
    parser.add_argument("--load-workers", type=int, default=8)
    parser.add_argument("--sample-seconds", type=int, default=10)
    args = parser.parse_args()
    if not 5 <= args.seconds <= 28800 or not 0 <= args.load_seconds < args.seconds * 0.8:
        parser.error("duration must be 5..28800 s and load shorter than 80% of duration")
    if (
        not 1 <= args.load_workers <= min(32, psutil.cpu_count())
        or not 1 <= args.sample_seconds <= 60
    ):
        parser.error("invalid load worker count or sampling interval")
    run(args)


if __name__ == "__main__":
    main()
