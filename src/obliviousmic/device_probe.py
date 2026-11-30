"""Disposable device-open preflight: hung driver calls die with this process."""

import json
import sys
from time import monotonic


def main():
    started = monotonic()

    def progress(stage):
        print(json.dumps({"stage": stage, "elapsed_seconds": monotonic() - started}), flush=True)

    progress("initializing")
    import sounddevice as sd

    from .device_identity import resolve_device

    options = json.loads(sys.argv[1])
    streams = []
    try:
        for direction in ("output", "input"):
            routes = (
                [item for item in options["routes"] if item["direction"] == direction]
                if "routes" in options
                else [
                    {
                        "device": options[direction + "_device"],
                        "rate": options[direction + "_rate"],
                        "channels": options[direction + "_channels"],
                    }
                ]
            )
            for route in routes:
                progress("opening_" + direction)
                factory = sd.OutputStream if direction == "output" else sd.InputStream
                streams.append(
                    (
                        direction,
                        factory(
                            device=resolve_device(sd, route["device"], direction),
                            samplerate=route["rate"],
                            channels=route["channels"],
                            dtype="float32",
                            blocksize=options.get("block", 0),
                            latency="low",
                            callback=lambda *args: None,
                        ),
                    )
                )
    finally:
        for direction, stream in reversed(streams):
            progress("closing_" + direction)
            stream.close()
    progress("ready")


if __name__ == "__main__":
    from .device_identity import SELECTION_ERRORS
    from .sdk import PublicModuleError

    try:
        main()
    except PublicModuleError as exc:
        if exc.code not in SELECTION_ERRORS:
            raise
        print(
            json.dumps({"stage": "failed", "elapsed_seconds": 0, "error_code": exc.code}),
            flush=True,
        )
        sys.exit(1)
