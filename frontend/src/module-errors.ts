import { packageErrorKey } from "./package-search";
export function moduleErrorKey(code: string): string | null {
  if (code.startsWith("package_") || code.startsWith("github_"))
    return packageErrorKey(code);
  const downloadErrors: Record<string, string> = {
    download_certificate_failed: "downloadCertificateFailed",
    download_tls_failed: "downloadTlsFailed",
    download_timeout: "downloadTimeout",
    download_dns_failed: "downloadDnsFailed",
    download_connection_failed: "downloadConnectionFailed",
    download_http_error: "downloadHttpError",
  };
  if (downloadErrors[code]) return downloadErrors[code];
  if (code.startsWith("asr_api_")) {
    if (/http_(401|403)$/.test(code)) return "asrApiCredentialsRejected";
    if (code === "asr_api_http_429") return "asrApiRateLimited";
    if (
      /http_5\d\d$/.test(code) ||
      ["asr_api_service_unavailable", "asr_api_request_timeout"].includes(code)
    )
      return "asrApiUnavailable";
    const errors: Record<string, string> = {
      asr_api_key_required: "asrApiKeyRequired",
      asr_api_key_invalid: "asrApiKeyRequired",
      asr_api_model_required: "asrApiModelRequired",
      asr_api_endpoint_invalid: "asrApiEndpointInvalid",
      asr_api_redirect_rejected: "asrApiRedirectRejected",
      asr_api_region_invalid: "asrApiRegionInvalid",
      asr_api_bailian_region_invalid: "asrApiBailianRegionInvalid",
      asr_api_bailian_endpoint_invalid: "asrApiBailianEndpointInvalid",
      asr_api_language_invalid: "asrApiLanguageInvalid",
      asr_api_provider_unknown: "asrApiLanguageInvalid",
      asr_api_audio_invalid: "asrApiAudioInvalid",
      asr_api_response_invalid: "asrApiResponseInvalid",
      asr_api_response_exceeds_limit: "asrApiResponseInvalid",
    };
    if (errors[code]) return errors[code];
    if (/http_\d+$/.test(code)) return "asrApiRequestRejected";
  }
  if (code.startsWith("translate_")) {
    if (/http_(401|403)$/.test(code)) return "translationCredentialsRejected";
    if (code.endsWith("http_429")) return "translationRateLimited";
    if (
      /http_5\d\d$/.test(code) ||
      ["translate_request_timeout", "translate_service_unavailable"].includes(
        code,
      )
    )
      return "translationUnavailable";
    const errors: Record<string, string> = {
      translate_api_key_required: "translationKeyRequired",
      translate_api_key_invalid: "translationKeyRequired",
      translate_endpoint_invalid: "translationEndpointInvalid",
      translate_model_required: "translationModelRequired",
      translate_region_invalid: "translationRegionInvalid",
      translate_language_invalid: "translationLanguageInvalid",
      translate_provider_unknown: "translationLanguageInvalid",
      translate_response_invalid: "translationResponseInvalid",
      translate_response_incomplete: "translationResponseInvalid",
      translate_response_exceeds_limit: "translationResponseInvalid",
      translate_engine_response_invalid: "translationEngineResponseInvalid",
      translate_language_unsupported: "translationLanguageUnsupported",
      translate_text_limit: "translationTextLimit",
    };
    if (errors[code]) return errors[code];
    if (/http_\d+$/.test(code)) return "translationRequestRejected";
  }
  const graphErrors: Record<string, string> = {
    module_dependencies_missing: "missingDependencies",
    module_dependency_conflict: "moduleDependencyConflict",
    module_dependency_install_failed: "moduleDependencyInstallFailed",
    module_dependency_resolution_failed: "moduleDependencyResolutionFailed",
    module_dependency_venv_required: "moduleDependencyVenvRequired",
    module_requirements_invalid: "moduleRequirementsInvalid",
    module_wheelhouse_invalid: "moduleWheelhouseInvalid",
    module_python_incompatible: "modulePythonIncompatible",
    module_python_bundle_invalid: "modulePythonBundleInvalid",
    module_python_bundle_incomplete: "modulePythonBundleInvalid",
    module_last_version: "moduleLastVersionHint",
    module_removal_busy: "moduleMaintenanceBusy",
    module_removal_changed: "moduleRemovalChanged",
    module_removal_cleanup_pending: "moduleRemovalCleanupPending",
    module_not_removable: "moduleNotRemovable",
    module_data_shared: "moduleRemovalSharedPrivate",
    module_batch_update_failed: "moduleBatchUpdateFailed",
    module_maintenance_busy: "moduleMaintenanceBusy",
    device_refresh_busy: "refreshAudioDevicesStopHint",
    device_refresh_failed: "refreshAudioDevicesFailed",
    soundboard_entries_invalid: "soundboardEntriesInvalid",
    soundboard_duplicate_entry: "soundboardDuplicate",
    soundboard_library_changed: "soundboardLibraryChanged",
    soundboard_audio_unavailable: "soundboardAudioUnavailable",
    soundboard_stop_before_edit: "soundboardStopBeforeEdit",
    soundboard_picker_unavailable: "soundboardPickerUnavailable",
    soundboard_picker_busy: "soundboardPickerBusy",
    soundboard_hotkey_unavailable: "soundboardHotkeyUnavailable",
    soundboard_shortcut_conflict: "soundboardShortcutConflict",
    soundboard_duplicate_source: "soundboardDuplicateSource",
    soundboard_playback_failed: "soundboardPlaybackFailed",
    soundboard_callback_failed: "soundboardCallbackFailed",
    app_audio_callback_failed: "applicationAudioCallbackFailed",
    hotkey_recording_requires_windows: "nativeHotkeyWindows",
    hotkey_recording_unavailable: "nativeHotkeyUnavailable",
    hotkey_recording_window_unavailable: "nativeHotkeyUnavailable",
    hotkey_recording_expired: "nativeHotkeyUnavailable",
    hotkey_recording_busy: "nativeHotkeyBusy",
    app_audio_requires_windows: "applicationAudioRequiresWindows",
    app_audio_list_failed: "applicationAudioListFailed",
    app_audio_settings_invalid: "applicationAudioSettingsInvalid",
    app_audio_application_required: "applicationAudioRequired",
    app_audio_application_missing: "applicationAudioMissing",
    app_audio_application_ambiguous: "applicationAudioAmbiguous",
    app_audio_feedback_target: "applicationAudioFeedback",
    app_audio_open_failed: "applicationAudioOpenFailed",
    app_audio_open_timeout: "applicationAudioOpenTimeout",
    app_audio_disconnected: "applicationAudioDisconnected",
    app_audio_not_running: "applicationAudioNotRunning",
    text_overlay_requires_windows: "textOverlayUnavailable",
    text_overlay_unavailable: "textOverlayUnavailable",
    text_overlay_hotkey_failed: "textOverlayHotkeyFailed",
    text_overlay_hotkey_invalid: "textOverlayHotkeyInvalid",
    text_overlay_hotkey_duplicate: "textOverlayHotkeyDuplicate",
    text_overlay_window_limit: "textOverlayWindowLimit",
    text_overlay_settings_invalid: "textOverlaySettingsInvalid",
    text_overlay_not_running: "textOverlayNotRunning",

    preview_changed_during_apply: "previewChangedDuringApply",
    live_parameters_inactive: "liveParametersInactive",
    live_parameters_node_not_applied: "liveParametersNotApplied",
    live_parameters_graph_switching: "liveParametersSwitching",
    private_model_asset_unavailable: "privateModelUnavailable",
    graph_apply_failed: "graphApplyFailed",
    graph_validation_failed: "graphValidationFailed",
    graph_resource_check_failed: "graphResourceFailed",
    graph_prepare_failed: "graphPrepareFailed",
    graph_persistence_failed: "graphPersistenceFailed",
    no_memory_for_warm_swap: "graphMemoryFailed",
    audio_burst_memory_budget_exceeded: "audioBurstMemoryBudgetExceeded",
    tts_azure_prosody_invalid: "ttsAzureProsodyInvalid",
    tts_qwen_parameters_invalid: "ttsRequestRejected",
    tts_qwen_model_required: "ttsRequestRejected",
    tts_qwen_region_invalid: "ttsRequestRejected",
    tts_qwen_workspace_invalid: "ttsQwenWorkspaceInvalid",
    tts_qwen_task_failed: "ttsRequestRejected",
    tts_qwen_stream_invalid: "ttsAudioInvalid",
    tts_response_exceeds_limit: "ttsAudioLimit",
  };
  if (graphErrors[code]) return graphErrors[code];
  if (/^tts_provider_http_(401|403)$/.test(code))
    return "ttsCredentialsRejected";
  if (code === "tts_provider_http_429") return "ttsRateLimited";
  if (/^tts_provider_http_4\d\d$/.test(code)) return "ttsRequestRejected";
  if (/^tts_provider_http_5\d\d$/.test(code)) return "ttsServiceUnavailable";
  if (
    ["tts_request_timeout", "tts_provider_unavailable_or_timeout"].includes(
      code,
    )
  )
    return "ttsServiceUnavailable";
  if (
    ["tts_audio_response_invalid", "tts_qwen_audio_response_invalid"].includes(
      code,
    )
  )
    return "ttsAudioInvalid";
  if (code === "tts_text_empty_or_too_long") return "ttsTextLimit";
  return null;
}
