# Voice-model integration

Official CAM++ and BSRNN packages are maintained by [ObliviousMic-Modules](https://github.com/Labiey/ObliviousMic-Modules). The framework provides the shared graph, resource, parameter-table and Gate contracts.

## Ports and timing

- CAM++ accepts `audio` and emits media-timed boolean ControlEvents on `decision`. Connect decision to `core.gate.control` and route the audio to be gated separately. Repeated decisions refresh the optional receive watchdog. Similarity, confidence and decision reasons are scalar monitor values.
- BSRNN accepts audio on `mixture` and emits audio on `separated`. It preserves the media time of emitted samples through inference and end-of-stream draining. BSRNN and CAM++ may run in independent branches.
- Gate owns its gain envelope, initial waiting, onset protection and receive timeout. Its default 200 ms onset buffer can open audio that is still buffered. A late `apply_next` control applies to audio that has yet to be emitted. A timeout of zero holds the last command until it is replaced or the session resets.

For audio formats, event ordering and end-of-stream rules, see the [Module API](MODULE_API_V1.md) and [DAG runtime](DAG_V1.md).

## Module-owned resources

The framework verifies and binds the required model roles through [module setup](MODULE_DISTRIBUTION_V1.md) and [Profile / Asset](PROFILE_ASSET_V1.md). A module can use its selected parameter table and model archive to resolve runtime resources. Private embeddings and initialized model artifacts belong to that archive.

The [CAM++ guide](https://github.com/Labiey/ObliviousMic-Modules/blob/main/docs/guides/CAMPLUS_ZH_CN.md) and [BSRNN guide](https://github.com/Labiey/ObliviousMic-Modules/blob/main/docs/guides/BSRNN_ZH_CN.md) describe initialization, tuning and module-specific processing.
