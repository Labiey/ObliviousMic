"""Host-owned endpoint roles, separate from installable processing modules."""

AUDIO_SOURCES = {
    "core.source",
    "core.file_source",
    "core.capture",
    "core.app_capture",
    "core.soundboard",
}
AUDIO_SINKS = {"core.sink", "core.file_sink", "core.device_sink"}
DATA_SOURCES = {"core.text_source", "core.metadata_source"}
DATA_SINKS = {"core.text_sink", "core.metadata_sink"}
ENDPOINT_TYPES = AUDIO_SOURCES | AUDIO_SINKS | DATA_SOURCES | DATA_SINKS
