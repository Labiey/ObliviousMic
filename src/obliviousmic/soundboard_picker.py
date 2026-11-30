"""User-invoked native file dialog; expose the chosen local path, never upload audio."""

import json
import os
import subprocess
import sys
from threading import Lock

from .sdk import PublicModuleError
from .soundboard import inspect_audio


class AudioFilePicker:
    def __init__(self):
        self.lock = Lock()
        self.process = None

    def pick(self):
        if sys.platform != "win32":
            raise PublicModuleError("soundboard_picker_unavailable")
        if not self.lock.acquire(blocking=False):
            raise PublicModuleError("soundboard_picker_busy")
        try:
            bootstrap = (
                "import sys,runpy;sys.path[:0]="
                + repr(sys.path)
                + ";runpy.run_module('obliviousmic.soundboard_picker',run_name='__main__')"
            )
            self.process = subprocess.Popen(
                [sys.executable, "-B", "-c", bootstrap],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            output, _ = self.process.communicate(timeout=120)
            if self.process.returncode or len(output) > 131072:
                raise ValueError
            path = json.loads(output)
            return inspect_audio(path) if path else {"cancelled": True}
        except PublicModuleError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError):
            raise PublicModuleError("soundboard_picker_unavailable") from None
        finally:
            self.close()
            self.lock.release()

    def close(self):
        process = self.process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)


def main():
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askopenfilename(
            parent=root,
            title="ObliviousMic · Select audio",
            filetypes=[("Audio", "*.wav *.flac *.mp3 *.ogg"), ("All files", "*.*")],
        )
        print(json.dumps(path, ensure_ascii=True), flush=True)
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
