"""Explicit registration entry point; SciPy is required only when this plugin is loaded."""

from .runtime import LoudnessModule, registration

__all__ = ["LoudnessModule", "registration"]
