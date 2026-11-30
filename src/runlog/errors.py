"""Runlog exception hierarchy."""

from __future__ import annotations


class RunlogError(Exception):
    """Base class for all Runlog errors."""


class ConfigError(RunlogError):
    """Invalid or missing configuration."""


class CassetteNotFound(RunlogError):
    """A cassette was requested but does not exist."""


class CassetteError(RunlogError):
    """A cassette is malformed or cannot be written."""


class ReplayMismatch(RunlogError):
    """The agent did not follow the recorded execution path."""


class RecordingError(RunlogError):
    """A run could not be recorded."""


class RecordedStepError(RunlogError, RuntimeError):
    """A recorded step raised an error that is being replayed."""
