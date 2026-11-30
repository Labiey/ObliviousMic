"""Disposable WASAPI process capture; stdout contains only bounded in-memory PCM."""

import json
import struct
import sys
from collections import deque
from time import monotonic, sleep


def list_applications():
    import psutil

    from .app_audio_windows import audio_session_pids

    applications = {}
    for pid in sorted(audio_session_pids()):
        try:
            process = psutil.Process(pid)
            name = process.name()
            for _ in range(32):
                parent = process.parent()
                if parent is None or parent.name().casefold() != name.casefold():
                    break
                process = parent
            applications[process.pid] = {"pid": process.pid, "name": name}
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return sorted(applications.values(), key=lambda item: (item["name"].casefold(), item["pid"]))[
        :512
    ]


def capture(pid, created):
    import psutil

    from .app_audio_windows import Loopback, apartment

    target = psutil.Process(pid)
    if target.create_time() != created:
        raise ValueError("target changed")
    with apartment():
        native = Loopback(pid)
        try:
            output = sys.stdout.buffer
            output.write(
                (
                    json.dumps({"ready": True, "target": {"pid": pid, "create_time": created}})
                    + "\n"
                ).encode("utf-8")
            )
            output.flush()
            if sys.stdin.buffer.read(1) != b"1":
                return
            native.start()
            pending = deque()
            queued, emitted, started = 0, 0, monotonic()
            next_check, status = started, 0
            first_packet = True
            while True:
                now = monotonic()
                if now >= next_check:
                    if not target.is_running():
                        return
                    next_check = now + 0.5
                for data, flags in native.packets():
                    if flags & 1 and not first_packet:
                        status |= 1
                    first_packet = False
                    if data:
                        pending.append(data)
                        queued += len(data)
                    if queued > 48000 * 8:
                        raise BufferError("capture queue exceeded")
                # Fixed 10 ms blocks with 30 ms scheduling allowance. Idle applications
                # still produce silence, allowing Merge and the rest of the graph to run.
                due = int(max(0, now - started - 0.03) * 100)
                if due - emitted > 50:
                    raise BufferError("capture stalled")
                while emitted < due:
                    block = bytearray()
                    while pending and len(block) < 3840:
                        part = pending.popleft()
                        take = min(3840 - len(block), len(part))
                        block.extend(part[:take])
                        queued -= take
                        if take < len(part):
                            pending.appendleft(part[take:])
                    block.extend(bytes(3840 - len(block)))
                    output.write(struct.pack("<I", status) + block)
                    output.flush()
                    status = 0
                    emitted += 1
                sleep(0.003)
        finally:
            native.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--list"]:
        print(json.dumps(list_applications()))
    else:
        try:
            from .app_audio import resolve_target, settings
            from .sdk import PublicModuleError

            if len(sys.argv) != 4 or sys.argv[1] != "--capture":
                raise ValueError("invalid application capture command")
            try:
                target = resolve_target(settings(json.loads(sys.argv[2])), own_pid=int(sys.argv[3]))
            except PublicModuleError as exc:
                print(json.dumps({"error": str(exc)}), flush=True)
                sys.exit(1)
            capture(target["pid"], target["create_time"])
        except Exception:
            # The parent supplies public error codes. Never expose app contents.
            sys.exit(1)
