"""Discard stale hashed WebUI files in setuptools' reusable build directory."""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class CleanWebBuild(build_py):
    def run(self):
        build_root = Path(self.build_lib).resolve()
        target = build_root / "obliviousmic"
        if target.exists():
            resolved = target.resolve()
            if resolved != target or not resolved.is_relative_to(build_root):
                raise RuntimeError("refusing to clean redirected package build directory")
            # Remove obsolete packages as well as stale static assets from the
            # reusable build directory. Source and runtime data are never here.
            shutil.rmtree(resolved)
        super().run()


setup(cmdclass={"build_py": CleanWebBuild})
