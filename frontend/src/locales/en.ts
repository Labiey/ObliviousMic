import zh from "./zh-CN";
const en: Record<keyof typeof zh, string> = {
  moduleEnvironmentReady:
    "Local dependencies and required model resources are ready.",
  moduleEnvironmentPending: "The local runtime environment is not ready yet.",
  moduleEnvironmentDependencies:
    "Missing or incompatible dependencies: {dependencies}. Restart the backend after installing them.",
  moduleEnvironmentResources:
    "Import or prepare the required models in module settings.",
  moduleEnvironmentInitialization:
    "No usable voice enrollment or baked-model configuration is available.",
  moduleEnvironmentConfiguration:
    "No usable model configuration is available. Check the module parameter tables.",
  moduleEnvironmentUnavailable:
    "This version did not load. Check dependencies and restart the backend.",
  moduleEnvironmentScope:
    "Checks local dependencies and models, without validating API credentials or cloud connectivity. One usable configuration is sufficient; individual nodes still require graph validation.",
  moduleAuthorDirect: "Author declaration: ready for direct installation.",
  moduleAuthorPreparation:
    "Author declaration: additional preparation required.",
  moduleAuthorUndeclared:
    "The author has not declared whether direct installation is supported.",
  moduleFrameworkWarning:
    "This framework version is outside the author's supported range (≥ {min}, < {max}). Advisory only; installation and execution remain available.",
  moduleDeclarationOnly:
    "This badge reflects only author declarations and the framework version range, not local dependency checks or a security review.",
  modulePreparationInstructions:
    "Read the module repository README to install dependencies or prepare models. Restart the backend after manually installing dependencies, then install the module.",
  moduleOpenRepository: "Open module GitHub repository",
  moduleRemovalCleanupPending:
    "The module was removed, but some files could not be cleaned up. Restart the backend to finish cleanup.",
  uninstallModuleVersion: "Uninstall this version",
  uninstallModuleVersionHint:
    "Remove this version's code; keep parameter tables, model archives and shared assets.",
  moduleLastVersionHint:
    "The only installed version cannot be uninstalled here. Use Delete module to remove everything.",
  moduleRemovalCurrentGraph:
    "The current editing graph contains this module. Continue deleting it?",
  moduleRemovalConfirm: "Completely delete this module?",
  moduleRemovalDataWarning:
    "Your module data will not be kept. All code versions, parameter tables, voice archives and module-owned models will be permanently deleted. Its nodes and attached connections will be removed from all saved previews; affected applied graphs will be invalidated and their running sessions stopped. Resources still used by other modules are retained.",
  moduleRemovalVersions: "Versions to delete: {versions}",
  moduleRemovalGraphs: "Affected processing graphs",
  moduleRemovalMainInvalidated: "Remove preview nodes; invalidate main",
  moduleRemovalPreviewCleaned: "Remove preview nodes",
  moduleRemovalShared:
    "Keep {count} public resources still used by other modules.",
  moduleRemovalChecking: "Checking module data and graph references…",
  moduleRemovalContinue: "Yes, delete everything",
  moduleRemovalFailed:
    "Deletion did not finish. Check the error and try again.",
  moduleRemovalChanged:
    "The module or graphs changed. Review the refreshed information and confirm again.",
  moduleNotRemovable:
    "This module was not installed as a package and cannot be deleted.",
  moduleRemovalSharedPrivate:
    "Other modules still share this module's private data; complete deletion is unavailable.",
  graphAutoResampling: "Automatic resampling",
  graphFormatsApplied: "Sample rates · Applied",
  graphFormatsPreview: "Sample rates · Draft preview",
  graphFormatsHint:
    "Ports show negotiated rates. Resampling arrows are spaced farther apart at the lower-rate end and closer together at the higher-rate end; select the edge for details. Draft rates update to actual device negotiation at start.",
  graphFormatsPending: "Sample rates · Not negotiated",
  packageSearchPlaceholder:
    "Search names, descriptions, keywords or publishers…",
  packagePopular: "Popular",
  packageAvailableCatalog: "Available catalog",
  packageSearchResults: "Search results",
  packageLoadMore: "Load more",
  packageRetry: "Retry",
  packageCached: "Using cached catalog · Updated {time}",
  packageCatalogEmpty:
    "Popular catalog is unavailable. Search by keyword or retry.",
  packageCatalogFallback:
    "The popular catalog is unavailable. You can still browse the results below.",
  packageCatalogUpdated: "Catalog updated {time}",
  searchPageSize: "Search results per page",
  searchPageSizeHint:
    "Applies to modules and themes on the next search or visit. An ongoing search keeps its page size.",
  searchThemes: "Search themes",
  findThemes: "Install new themes",
  packageSearchExpired: "This search has expired. Refresh to search again.",
  packageSelectionChanged:
    "The published package changed. Refresh and select it again.",
  packageSourceConflict:
    "This package ID conflicts with another source or an installed package and cannot be overwritten.",
  packageRateLimited:
    "GitHub requests are temporarily limited. Loaded results remain; retry later.",
  packageSearchLimit:
    "This GitHub search reached its scan limit. Use more specific keywords.",
  packageIntegrityFailed:
    "The package differs from its declaration. Installation was cancelled.",
  packageSearchUnavailable:
    "The request could not finish. Displayed results remain; please retry.",
  packageInstallJob: "Install package",
  packageInstalling: "Installing…",

  moduleUpdateAll: "Update all to latest",
  moduleCleanupOld: "Remove old module versions",
  moduleUpdateAllHint:
    "Update installed official modules. Clicking trusts code from the official repository; no other modules are installed.",
  moduleCleanupHint:
    "Keep the newest, active and graph-referenced versions. Remove unused old code only; models and parameter tables stay.",
  moduleMaintenanceHint:
    "Updates do not change versions pinned by graphs. Cleanup keeps active and referenced versions; models and parameter tables stay.",
  moduleMaintenanceBusy:
    "Background tasks are running. Module maintenance will be available when they finish.",
  moduleUpdateSummary:
    "Updated {count} modules · Skipped {skipped} · Failed {failed}",
  moduleCleanupSummary:
    "Removed {count} old versions · Kept {skipped} · Failed {failed}",
  moduleMaintenanceDetails: "View details",
  moduleCleanupActive: "Active version; kept",
  moduleCleanupReferenced: "Referenced by a graph or running route; kept",
  moduleUpdateNoSource: "No official update source; skipped",
  moduleUpdateNewerInstalled:
    "A newer local version is installed; no downgrade",
  moduleMaintenanceFailed:
    "Operation failed; check dependencies, network or file permissions",
  moduleBatchUpdateFailed:
    "Some modules could not be updated. Successful updates are retained; see task details.",
  manageModule: "Manage module",
  moduleVersionCount: "{count} versions",
  installedBuiltin: "Built-in",
  installedLocalPackage: "Local module",
  installedModuleDescriptionFallback:
    "An installed extension with independent parameter tables, ready to add to a graph.",
  installedDelayDescription:
    "Delay audio by a specified number of milliseconds to adjust route timing.",
  installedGateDescription:
    "Smoothly gate audio from control commands, with onset protection and an optional command timeout.",
  installedMergeDescription:
    "Align continuous audio and mix in generated audio as it arrives. Input ports expand as connections are added.",
  installedVolumeDescription:
    "Adjust volume directly with smooth live changes and optional peak limiting.",
  installedLoudnessDescription:
    "Automatically adjust gain toward a loudness target and limit output peaks.",
  updating_modules: "Updating installed modules",
  themeCustomize: "Customize current theme",
  themeCustomizeHint:
    "Settings are saved per theme and shared across its versions. Leave a field empty or choose Inherit theme to use its original style. Preview before saving; audio processing is unaffected.",
  themeInherit: "Inherit theme",
  themeSettingsLoading: "Loading theme settings…",
  themeSaveAppearance: "Save appearance",
  themePreviewChanges: "Preview changes",
  themeCancelPreview: "Cancel preview",
  themeRestoreDefaults: "Restore defaults",
  themePreviewHint:
    "Previewing unsaved changes. Cancel or leave this page to restore the saved appearance.",
  themeSettingsSaved:
    "Appearance saved and applied. It will remain after reloading.",
  theme_setting_invalid:
    "Invalid theme setting. Check color formats, numeric ranges and selected images.",
  theme_settings_conflict:
    "Another page changed these settings. Reopen Settings before saving.",
  volumeModuleName: "Volume Control",
  delayModuleName: "Audio Delay",
  gateModuleName: "Audio Gate",
  mergeModuleName: "Audio Merge",
  loudnessModuleName: "Loudness Normalization",
  parameterVolume: "Volume",
  volumeExact: "Exact volume",
  volumeActualGain: "Amplitude gain",
  volumeSmoothing: "Gain transition time",
  volumeLimiterEnabled: "Enable lookahead limiter",
  volumeLookahead: "Lookahead time",
  volumePeakCeiling: "Output peak ceiling",
  volumeLimiterAttack: "Limiter attack",
  volumeLimiterRelease: "Limiter release",
  volumeMappingHint:
    "0 mutes; 1 preserves volume. Gain = volume^1.67. Values 2 and 5 approximate 2× and 5× perceived loudness; perception depends on the content and device. The display shows mapped gain; limiting may reduce the final gain.",
  volumeSmoothingHint:
    "Live changes ramp from the current gain to the new gain over 20 ms by default. 0 changes immediately.",
  volumeLimiterHint:
    "Sample peaks default to −1 dBFS; lookahead adds the selected latency. Disable if a downstream limiter already protects peaks.",
  volumeModuleDescription:
    "Manual fixed volume control, separate from automatic target_lufs loudness normalization. Adjust the slider or exact value, then save. During playback, use Save and update live parameters for a smooth change.",
  catalogCampplusName: "Voiceprint Recognition · CAM++",
  catalogBsrnnName: "Target Speaker Separation · BSRNN",
  catalogWhisperName: "Speech Recognition · Whisper",
  catalogBroadcastName: "Audio Noise Removal · NVIDIA Broadcast",
  catalogDenoiseName: "General Speech Denoising · DPDFNet",
  catalogTtsName: "Cloud Text-to-Speech",
  catalogSubtitlesName: "Floating Subtitles",
  catalogAsrApiName: "Cloud Speech Recognition",
  catalogLatestVersion: "Latest version",
  catalogNotInstalled: "Not installed",
  downloadCertificateFailed:
    "The download certificate could not be verified. Check system certificates, proxy settings or HTTPS inspection software.",
  downloadTlsFailed:
    "The download TLS connection failed. Check your network, proxy and security software.",
  downloadTimeout:
    "The download connection or read timed out. Retry or import an official module ZIP manually.",
  downloadDnsFailed:
    "The download hostname could not be resolved. Check your network and DNS settings.",
  downloadConnectionFailed:
    "Cannot connect to the download server. Check your network, proxy and firewall.",
  downloadHttpError:
    "The download server returned an error. Retry later or import the module ZIP from official Releases.",
  asrApiDescription:
    "Recognizes speech through OpenAI-compatible services, Azure Speech or Alibaba Cloud Bailian and returns final text per segment. No local model needed; configure the provider key and region or endpoint.",
  asrApiBailianKey: "Bailian API Key",
  asrApiBailianRegion: "Bailian region",
  asrApiBailianModel: "Bailian recognition model",
  asrApiBailianBaseUrl: "Custom Bailian base URL",
  asrApiBailianITN: "Normalize number formatting (ITN)",
  asrApiBailianRegionInvalid:
    "Select Beijing or Singapore and use an API key from that region.",
  asrApiBailianEndpointInvalid:
    "Use an official Bailian or workspace HTTPS base URL ending in /compatible-mode/v1.",
  asrApiAzureLanguage: "Azure recognition language",
  asrApiMaxSegment: "Maximum speech segment",
  asrApiSilence: "Silence before submission",
  asrApiMinimumSpeech: "Minimum speech duration",
  asrApiSilenceLevel: "Segmentation silence threshold",
  asrApiCredentialsRejected:
    "Speech service authentication failed. Check the key, region and resource permissions.",
  asrApiRateLimited:
    "Speech service rate limit reached. Retry later or check your quota.",
  asrApiUnavailable:
    "Speech service is unavailable or timed out. Check the network and endpoint.",
  asrApiKeyRequired:
    "Enter a valid API key for the selected service. Local unauthenticated servers may leave it empty.",
  asrApiModelRequired:
    "Enter a transcription model available on the selected service.",
  asrApiEndpointInvalid:
    "Invalid speech endpoint. Use HTTPS remotely or HTTP locally, without credentials or query parameters in the URL.",
  asrApiRedirectRejected:
    "The speech service redirected the request. Enter its correct endpoint directly.",
  asrApiRegionInvalid: "Enter the Azure Speech resource's valid region.",
  asrApiLanguageInvalid: "Check the selected speech provider and language.",
  asrApiAudioInvalid:
    "The recognizer received an invalid audio format or nonfinite samples.",
  asrApiResponseInvalid:
    "The speech service returned an invalid or oversized result.",
  asrApiRequestRejected:
    "Speech request rejected. Check the endpoint, model and service configuration.",
  parameterMode: "Processing mode",
  parameterDenoiseMix: "Denoised mix",
  parameterDenoiseMixHint:
    "1 is fully denoised, 0 is original audio. Blend to retain some original sound; adjustable live.",
  denoiseDescription:
    "Suppresses background noise locally while retaining speech, with Light and Enhanced modes. Includes both DPDFNet ONNX models for 48 kHz speech; no voice enrollment or cloud key needed.",
  refreshAudioDevices: "Refresh audio devices",
  refreshingAudioDevices: "Refreshing audio devices…",
  refreshAudioDevicesStopHint:
    "Stop audio sessions before refreshing the device list.",
  refreshAudioDevicesFailed:
    "Could not refresh audio devices. Please try again.",
  audioDeviceUnavailable: "Device disconnected or ambiguous — select again",
  deviceSelectionRequired:
    "This selection has no stable identity. Select the device again and save.",
  deviceAmbiguous:
    "Device identity is ambiguous. Give the devices distinct names in system settings.",
  deviceDisconnected:
    "The selected audio device disconnected. Reconnect it before starting again.",
  audioDevicesRefreshed: "Audio device list refreshed",

  soundboardDiscardRefresh: "Discard unsaved changes and refresh",
  soundboardTitle: "Soundboard",
  soundboardOverlap: "Allow overlapping playback",
  soundboardFade: "Fade in/out duration (ms)",
  soundboardFadeHint:
    "0 disables fading. For example, 200 fades linearly from 0% to 100% over the first 200 ms and back to 0% at the natural end. Each playback fades independently; overlapping fade regions in short clips use the lower gain. Range: 0–10000 ms. Save and restart the session to apply. Esc still stops immediately.",
  soundboardFadeInvalid:
    "Enter a whole number of milliseconds from 0 to 10000.",
  soundboardOverlapHint:
    "When off, a new trigger replaces the current clip. When on, each trigger adds a new playback from the beginning, up to 8 simultaneous clips; further triggers are ignored at the limit. Save and restart the session to apply.",
  soundboardEscapeHint:
    "Press Esc while clips are playing or loading to stop them all. Esc passes through when idle and is reserved for stopping, so it cannot be a playback shortcut.",
  soundboardHint:
    "Manage shared clips. Save, add this input to the graph and start the session. Shortcuts play clips, optional overlap keeps existing playback, and Esc stops all clips.",
  soundboardNew: "New audio entry",
  soundboardRename: "Rename audio entry",
  soundboardDelete: "Delete audio entry",
  soundboardName: "Name",
  soundboardNewHint:
    "Name the clip, then assign a shortcut and choose a local audio file.",
  soundboardDeleteHint:
    "Remove the entry “{name}”. The original audio file is kept.",
  soundboardSelect: "Select an entry first",
  soundboardDuplicate: "Duplicate name or shortcut. Use a different one.",
  soundboardEntryLimit: "Up to 64 audio entries are supported.",
  soundboardHotkey: "Shortcut",
  soundboardPath: "Audio path",
  soundboardChooseFile: "Open… choose audio",
  soundboardRecordHotkey: "Record playback shortcut for “{name}”",
  soundboardHotkeySaveHint:
    "Reset and save to clear the shortcut. Save settings below the list; changes apply when the next session starts.",
  soundboardEmpty: "No clips yet. Choose New to add one.",
  soundboardReload: "Refresh list",
  soundboardReadyHint:
    "Use configured shortcuts to play; idle output is silent",
  soundboardAudioUnavailable:
    "Audio is missing, unsupported or unreadable. Choose a WAV, FLAC, MP3 or OGG file.",
  soundboardStopBeforeEdit:
    "Stop the soundboard endpoint session before saving the list.",
  soundboardLibraryChanged:
    "The clip list changed in another view. Refresh before editing.",
  soundboardPickerUnavailable:
    "Cannot open the native file chooser. Check Python/Tk and retry.",
  soundboardPickerBusy:
    "A file chooser is already open. Complete or cancel it first.",
  soundboardHotkeyUnavailable:
    "Cannot register playback shortcuts. Check Windows permissions or security prompts.",
  soundboardShortcutConflict:
    "A clip shortcut conflicts with the text overlay. Change it before starting.",
  soundboardDuplicateSource:
    "Use one soundboard input per graph; fan out its output for multiple routes.",
  soundboardCallbackFailed:
    "Could not deliver soundboard audio to the graph. The session stopped; diagnostics were retained.",
  applicationAudioCallbackFailed:
    "Could not deliver application audio to the graph. The session stopped; diagnostics were retained.",
  soundboardPlaybackFailed: "Playback failed. Stop and restart the session.",
  soundboardEntriesInvalid:
    "Invalid clip list. Check names, paths and shortcuts.",
  nativeHotkeyStarting: "Connecting native recorder…",
  nativeHotkeyListening: "Native recording active — press a shortcut",
  nativeHotkeyStopped: "Recording stopped. Save the result or record again.",
  nativeHotkeyRetry: "Record again",
  nativeHotkeyUnavailable:
    "Cannot start native recording. Check permissions or security software prompts, then retry.",
  nativeHotkeyWindows: "Native shortcut recording requires Windows.",
  nativeHotkeyBusy: "Another recorder is active. Close it before retrying.",
  recordOverlayHotkey: "Record show/hide shortcut",
  recordHotkey: "Record keys",
  resetHotkey: "Reset",
  hotkeyUnset: "No shortcut set",
  hotkeyPressKeys: "Press a new key combination",
  hotkeyRecordArea: "Shortcut recording area",
  hotkeyRecordHint:
    "Wait for native recording, then press a shortcut, including Ctrl+T or Ctrl+W. Esc cancels; changing windows or 30 seconds stops recording.",
  hotkeyResetHint:
    "Reset and save to disable the shortcut. Save and apply the graph to activate node changes.",
  hotkeyUnsupported:
    "Use modifiers with a letter, digit, Space, Tab, Enter or `, or use F1–F24 alone.",
  applicationAudioEndpoint: "Application audio input",
  applicationAudioHint:
    "Capture the selected application and its children. Connect to Merge, ASR or audio output. Never falls back to system-wide audio.",
  applicationAudioSwitch: "Switch capture now",
  applicationAudioSwitched: "Target switched for this session.",
  applicationAudioCapturing: "Capturing",
  applicationAudioWaiting: "Waiting for application · silent",
  applicationAudioLiveHint:
    "Switching affects this session immediately. To keep the selection for next start, select it in graph node settings and save the current configuration.",
  applicationAudioSwitchFailed:
    "Could not switch capture. Check the current graph and endpoint session.",
  applicationAudioNotRunning:
    "This application audio source is not running. Start the endpoint session first.",
  applicationAudioApplication: "Target application",
  applicationAudioChoose: "Choose an application",
  applicationAudioRefresh: "Refresh applications",
  applicationAudioSessionHint:
    "Lists applications with audio sessions. Play audio once, then refresh if missing. Multiple instances are distinguished by PID.",
  applicationAudioManual: "Specify an application or process manually",
  applicationAudioPidHint: "0 finds the application automatically",
  applicationAudioSaveHint:
    "Saved with the graph. An empty or unavailable target produces silence without blocking startup. Automatic matching connects when the application starts.",
  applicationAudioRouteHint:
    "Choose the application in the graph node settings",
  applicationAudioRequiresWindows:
    "Requires Windows 11 or Windows build 20348 or later.",
  applicationAudioListFailed:
    "Cannot read application audio sessions. Refresh and try again.",
  applicationAudioSettingsInvalid:
    "Invalid application audio settings. Check the executable name and PID.",
  applicationAudioRequired: "No valid application selected. Output is silent.",
  applicationAudioMissing:
    "The app is not running or its PID exited. Output is silent while waiting for the target.",
  applicationAudioAmbiguous:
    "Multiple instances match. Choose a specific PID in the node settings.",
  applicationAudioFeedback:
    "Cannot capture this ObliviousMic process or its ancestors to avoid feedback.",
  applicationAudioOpenFailed:
    "Cannot open application loopback. Check the app, permissions or security software prompts.",
  applicationAudioOpenTimeout:
    "Opening application audio timed out. Check permissions or security software prompts.",
  applicationAudioDisconnected:
    "The application exited or capture disconnected. Output is silent while waiting to reconnect.",
  translationEngineKey: "API key / token / access key ID",
  translationEngineSecret: "API secret / secret key",
  translationEngineAppId: "Application ID",
  translationBaiduInterface: "Baidu interface",
  translationDeeplPlan: "DeepL plan",
  translationTencentRegion: "Tencent region",
  translationEngineResponseInvalid:
    "The web engine returned an unrecognized result, changed its API, or requires verification. Choose another engine or an official API.",
  translationLanguageUnsupported:
    "This engine does not support the selected target language. Choose another engine.",
  translationModuleName: "Text Translation",
  translateDescription:
    "Translates recognized or entered text between Chinese, English, Japanese and more. Supports key-free web engines, translation APIs and OpenAI-compatible endpoints; connect subtitles or TTS next.",
  translationSourceLanguage: "Source language",
  translationTargetLanguage: "Target language",
  translationFinalOnly: "Translate final segments only",
  translationSkipSameLanguage:
    "Skip translation when the target language matches",
  translationSkipSameLanguageHint:
    "Pass matching text downstream without contacting the translation service. Uses the configured source or upstream language first, then local detection. Short or uncertain text is translated normally; Simplified and Traditional Chinese are distinct.",
  translationApiKey: "API key",
  translationBaseUrl: "Service base URL",
  translationModel: "Model name",
  translationSourceHint:
    "auto uses the upstream language when known, otherwise asks the service to detect it.",
  translationFinalHint:
    "Recommended. Disabling sends each partial revision and can increase cost; TTS still speaks final results only.",
  translationBaseHint:
    "Enter the compatible API base URL (usually ending in /v1). Loopback supports HTTP; cloud requires HTTPS.",
  translationKeyRequired:
    "Enter a valid key for the selected translation provider. Local compatible services may leave it blank.",
  translationEndpointInvalid:
    "Use loopback for local HTTP or HTTPS for cloud, without credentials or query parameters in the URL.",
  translationModelRequired:
    "Enter an available model name for your translation service.",
  translationRegionInvalid:
    "Check the Azure Translator region; global resources may leave it blank.",
  translationLanguageInvalid:
    "Select a valid translation provider and language.",
  translationCredentialsRejected:
    "Translation credentials or permissions were rejected. Azure Translator and Speech/TTS access may differ.",
  translationRateLimited:
    "Translation quota or rate limit reached. Check quota and retry later.",
  translationUnavailable:
    "Translation service unavailable or timed out. Check the URL, network and local service.",
  translationResponseInvalid:
    "The provider returned invalid, truncated or oversized text. No translation was emitted.",
  translationTextLimit:
    "Text is empty or exceeds the segment character limit. Shorten upstream segments.",
  translationRequestRejected:
    "The translation request was rejected. Check the model, language and service configuration.",
  overlayEnabled: "Enable floating window",
  overlayOpacity: "Window opacity",
  overlayWidth: "Window width",
  overlayHeight: "Maximum window height",
  overlayX: "Window X",
  overlayY: "Window Y",
  overlayFontSize: "Font size",
  overlayLanguage: "Window language",
  overlayHotkey: "Show/hide hotkey",
  overlayHideAfterSend: "Hide after sending",
  overlayStartHidden: "Start hidden",
  overlayClickThrough: "Click through",
  overlayMaxSentences: "Sentences to retain",
  overlayDisplaySeconds: "Caption lifetime",
  overlayHotkeyHint:
    "Click to record. Reset and save to disable. Press to show/hide the window; matching keys are consumed while running.",
  overlayXHint:
    "-1 centers the window horizontally; otherwise use desktop coordinates.",
  overlayYHint: "-1 places the window near the bottom of the screen.",
  overlayClickThroughHint:
    "Pass mouse input through captions. Disable to drag the title or resize from the lower-right corner.",
  overlayDisplaySecondsHint:
    "0 keeps the most recent sentences until replaced; otherwise each sentence expires after this many seconds.",
  overlayHideAfterSendHint:
    "Hide after the session accepts the text; the hotkey can reopen the window.",
  showTextOverlay: "Show floating window",
  hideTextOverlay: "Hide floating window",
  textOverlaySettingsHint:
    "Window settings belong to this graph. Validate and apply, then start the endpoint session. Enter sends; Esc hides.",
  textOverlayUnavailable:
    "Cannot open the window. Check Windows and the Python/Tk runtime.",
  textOverlayHotkeyInvalid:
    "Use Ctrl/Alt/Shift/Win plus one key, or a standalone F1–F24.",
  textOverlayHotkeyDuplicate:
    "Floating text inputs and subtitle windows must use different hotkeys in the same graph.",
  textOverlayHotkeyFailed:
    "Cannot install the window hotkey. Check permissions or choose a different key.",
  textOverlaySettingsInvalid:
    "Invalid floating window size, opacity or sentence retention settings.",
  textOverlayNotRunning:
    "Enable the window and start its endpoint session first.",
  textOverlayWindowLimit:
    "At most eight floating text windows can be enabled in one graph.",

  parameterNumericRange: "Enter a valid number between {min} and {max}.",
  audioBurstMemoryBudgetExceeded:
    "Audio buffers exceed the 128 MiB memory budget. Reduce utterance length, output channels or output devices.",
  ttsAzureProsodyInvalid:
    "Azure rate must be 0.5–2.0 and pitch must be 0.5–2.0.",
  parameterAzureRate: "Speaking rate",
  parameterAzurePitch: "Pitch",
  parameterAzureRateHint:
    "1.0 keeps the original rate; lower slows down, higher speeds up. Validate and apply after editing.",
  parameterAzurePitchHint:
    "1.0 keeps the original pitch; lower decreases it, higher increases it. Support depends on the selected voice.",

  parameterOnsetProtection: "Onset protection",
  parameterOnsetProtectionHint:
    "Default 200 ms; 0 disables; adjust in 10 ms steps. Buffers raw audio before gating so an open command can recover an unplayed onset. Adds the same output delay. Reapply the graph after changing.",
  identityOnsetBuffering:
    "Priming the onset buffer; output is temporarily silent",
  identityOnsetBuffer: "Onset protection {ms} ms · Buffered {buffered} ms",
  identityControlTimeout: "Control updates stopped; timeout closed the Gate",
  identityDecisionTrue: "Identity accepted",
  identityDecisionFalse: "Identity rejected",
  parameterDelay: "Audio delay",
  parameterControlTimeout: "Control timeout",
  parameterOpenThreshold: "Open threshold",
  parameterCloseThreshold: "Close threshold",
  parameterOpenHold: "Open condition hold",
  parameterCloseHold: "Close condition hold",
  parameterMinOpen: "Minimum open time",
  parameterMinClose: "Minimum closed time",
  parameterEmaOpen: "Confidence rise smoothing",
  parameterEmaClose: "Confidence fall smoothing",
  parameterFastScore: "Fast-open score",
  parameterFastEnergy: "Fast-open minimum input level",
  parameterVeto: "Veto threshold",
  parameterSilenceEnergy: "Silence-close level",
  parameterSilenceDuration: "Silence hold",
  parameterFadeIn: "Open fade-in",
  parameterFadeOut: "Close fade-out",
  parameterDelayHint:
    "Converted using the negotiated sample rate. Place before Gate for onset protection; adds the same output latency.",
  parameterControlTimeoutHint:
    "0 keeps the last command. Otherwise each new command, including repeated true, renews the timer; missing updates close the Gate.",
  parameterOpenThresholdHint:
    "Similarity threshold, above the close threshold. Lower values admit more speech; smoothing, veto and hold still apply.",
  parameterCloseThresholdHint:
    "Must be below the open threshold. Higher values close sooner. Separate thresholds reduce rapid switching.",
  parameterFastScoreHint:
    "Effective value is capped at the open threshold. Fast opening also requires the minimum input level.",
  parameterVetoHint:
    "Effective value is kept below the close threshold. A lower veto-channel score blocks opening.",
  identityNoReading: "No reading",
  identityConfidence: "Owner voice confidence · CAM++",
  identityConfidenceHint:
    "Live decisions from the applied graph; no additional microphone capture. Scores are similarity, not probability. Markers show the current CAM++ thresholds.",
  identityStopped: "Route stopped or monitor disconnected; no live decisions.",
  identityNotInGraph: "The applied graph has no CAM++ node.",
  identityWaiting: "Waiting for a fresh identity decision",
  identityRawScore: "Raw similarity",
  identitySmoothed: "Smoothed confidence",
  identityEnergy: "Input energy",
  identityNoGate:
    "No directly connected Gate; confidence and identity decisions remain available.",
  identityGateOpen: "Open",
  identityGateClosed: "Closed",
  identityLowConfidence: "Confidence has not met the open condition",
  identityVeto: "Vetoed by low identity score",
  identitySilence: "Sustained low energy triggered silence close",
  identityTimeout:
    "Identity decision missing at the deadline; late policy applied",
  identityManualOpen: "Control signal requests open",
  identityManualClosed: "Control signal requests closed",
  identityAttack: "Threshold reached; waiting for attack condition",
  identityVetoScore: "Veto channel",
  identityOpenThreshold: "Open",
  identityCloseThreshold: "Close",

  deleteModelArchive: "Delete model archive",
  deleteModelArchiveHint:
    "Delete model archive “{name}”? Private files unused by other archives will be removed. Public models and other modules’ archives are retained. References from tables, graphs or active jobs must be removed first.",
  modelArchiveInUse:
    "This archive is referenced by parameter tables, graphs or active jobs. Select another archive in those tables and save, stop devices and apply the updated graphs, then wait for jobs to finish before deleting.",
  modelArchives: "Model archives",
  selectedModelArchive: "Current model archive",
  modelArchivesHint:
    "Module-owned archives are shared across versions, separately from runtime parameters.",
  newModelArchive: "New model archive",
  renameModelArchive: "Rename model archive",
  modelArchiveName: "Archive name",
  newModelArchiveHint:
    "Create an empty archive, then enroll or prepare it using speech. Existing models remain intact.",
  archiveReady: "Ready",
  archiveNotInitialized: "Not initialized",
  unavailableModelArchive: "Archive unavailable; select or create one",
  archiveContains: "Archive type: {kind}",
  archiveReferenceHint:
    "This parameter table references the selected archive. Use Save settings below to save the selection. Changing archive contents affects other tables referencing it.",
  validateArchiveHint:
    "Check the current archive’s file integrity and format. No recording or preparation is performed. See task history for results.",
  advancedModelSources: "Advanced: override model sources",
  advancedModelSourcesHint:
    "Usually unnecessary. Overrides take precedence over automatic selection; ensure they match the current archive.",
  closeConfigurationDialog: "Close dialog",
  newConfiguration: "New",
  deleteConfiguration: "Delete",
  copyConfiguration: "Copy",
  copyNamedGraph: "Copy processing graph “{name}”",
  copyGraphHint:
    "Create an independent copy of the saved graph named “分支 · original name”, without switching or applying it.",
  createConfiguration: "Create",
  confirmRename: "Save name",
  confirmDelete: "Delete",
  closeManager: "Done",
  parameterTableName: "Parameter table name",
  renameParameterTableTitle: "Rename parameter table",
  renameProcessingGraph: "Rename processing graph",
  deleteGraphTitle: "Delete processing graph",
  newParameterTableHint:
    "Create a new parameter table using the defaults provided by the module.",
  newProcessingGraphHint:
    "Start a new processing graph with microphone input connected directly to audio output.",
  deleteParameterTableHint:
    "Delete the parameter table “{name}”? Enrolled voices and model files will be kept.",
  deleteGraphHint:
    "Delete the processing graph “{name}”? Module parameter tables and model files will be kept.",
  renameConfigurationHint:
    "Choose a new name for “{name}”. Existing settings and resources stay the same.",
  manageGraphsHint:
    "Copy saved graph configurations into independently stored graphs. Linked module parameter tables remain shared. Switch away from the current graph before deleting it.",
  currentGraphBadge: "In use",
  deleteNamedGraph: "Delete processing graph “{name}”",
  configurationNameExample: "For example: Everyday calls",

  reusableInitialization: "Reuse enrolled or prepared resources",
  currentTableInitialization:
    "Initialize new resources for this parameter table",
  cannotDeleteActiveGraph:
    "Switch to another graph before deleting this graph.",
  runtimeConflict:
    "The active graph changed. Refresh before saving and applying.",
  stopBeforeApply:
    "Stop audio devices before Validate and apply. You can save the configuration first; the current route is unchanged.",
  saveCurrentConfiguration: "Save current configuration",
  saveLayout: "Save layout",
  saveLayoutHint:
    "Save these position changes without stopping devices or reloading models. Other unapplied edits still require Validate and apply.",
  previewLayoutEditing: "Unsaved layout",
  graphState: "Graph state",
  graphMainState: "main · Stable graph",
  previewEditing: "Unsaved edits",
  previewApplying: "Saved · Validating",
  previewChecking: "Checking status",
  previewMatchesMain: "Matches main",
  previewSaved: "Saved · Not applied",
  mainApplying: "Validating and applying",
  mainApplied: "Applied",
  mainNotApplied: "Not applied",
  liveParametersStopped:
    "main is still applied; devices are stopped. Start devices to update live parameters.",
  previewStateHint:
    "Editable draft. Saving keeps edits without changing the audio route.",
  mainStateHint:
    "Successfully applied stable graph. Failed applications leave it unchanged.",
  previewOffline: "Process the editable draft offline",
  previewChangedDuringApply:
    "The draft or a parameter table changed during model preparation. Application was cancelled and main is unchanged. Review the latest configuration and retry.",
  saveCurrentConfigurationHint:
    "Save the current graph, device routes, and edits to linked parameter tables while audio is processing.",
  validateAndApply: "Validate and apply",
  validateAndApplyHint:
    "Save edits, validate this graph, load models and switch routes. Stop devices first.",
  nodeUpdateAvailable: "Update available · v{version}",
  nodeModuleUnavailable: "Module unavailable",
  nodeVersionMismatch:
    "Node {node} uses v{current}; installed version is v{installed}. Updating creates a new parameter table, keeps supported settings and credentials, and removes retired fields for this node only. Check connections, then validate and apply.",
  nodeUpgradeFailed:
    "Node update failed. Check the local connection and retry.",
  nodeUpgradeIncompatible:
    "Some existing values are no longer supported, such as a retired provider. Select or create a compatible parameter table for this node, then retry the update.",
  upgradeNodeVersion: "Update this node to v{version}",
  nodeVersionUpdated:
    "Node and new parameter table updated in the draft. Check connections, then Validate and apply.",
  saveAndApply: "Save and apply",
  deleteProcessingGraph: "Delete another graph",
  newProcessingGraph: "New graph",
  processingGraphName: "Graph name",
  manageGraphs: "Manage graphs",
  currentProcessingGraph: "Current graph",
  moduleTableHint:
    "Each table stores its own settings. New tables start with module defaults.",
  nodeTableHint:
    "Edits affect all nodes using this table. Create another table for different settings.",
  tableSettingsSaved:
    "Settings saved. Update live parameters or validate and apply the graph to use them.",
  saveSettings: "Save settings",
  lastParameterTable: "Keep at least one parameter table.",
  deleteParameterTable: "Delete table",
  renameParameterTable: "Table name",
  newParameterTable: "New table",
  newParameterTableName: "New table name",
  selectParameterTable: "Parameter table",
  parameterTables: "Parameter tables and settings",
  presetLinkIncompatible:
    "A table is incompatible with a pinned node version in this graph. Update that node or select a compatible table, then Validate and apply. Saved edits are retained; the running route is unchanged.",
  presetLinkUnavailable:
    "The linked preset is unavailable. Refresh presets or unlink it and save parameters.",
  presetInUse:
    "A saved graph still references this table. Select another table for those nodes and save before deleting.",
  presetCreatedLinked:
    "Preset created and linked. Click Save parameters to persist the link.",
  presetLinked:
    "Preset linked. Edits are shared with linked nodes. Click Save parameters to persist them.",
  unlinkedParameters: "Independent parameters (no preset link)",
  parametersSavedHot:
    "Parameters saved. Live changes are queued for active nodes linked to the same preset. Other fields require Apply graph.",
  saveAndUpdateHot: "Save and update live parameters",
  livePresetSwitchHint:
    "After selecting a table or editing parameters, use Save and update live parameters for subsequent processing. In-flight requests finish with their current settings.",
  livePresetRequiresReprepare:
    "This table changes settings that require preparation. Stop devices, then validate and apply. The running graph is unchanged.",
  saveParameters: "Save parameters",
  jobTimeLocal: "Local time, to the second",
  jobCreatedAt: "Submitted",
  jobStartedAt: "Started",
  jobFinishedAt: "Ended",
  jobLegacyRecordedAt: "Historical file time (submission time unknown)",
  jobTimeUnknown: "No timestamp in this legacy record",
  privateModelUnavailable:
    "The override is not an available private model for this identity. Clear model_asset to use the matching model automatically. Public templates are for initialization only.",
  graphApplyFailed:
    "Graph application failed; the new draft is not active. Check the job details.",
  graphValidationFailed:
    "Graph structure or settings are invalid. Validate the graph and correct connections or parameters.",
  graphResourceFailed:
    "Model asset or resource checks failed. Check the selected identity and model.",
  graphPrepareFailed:
    "Module preparation or health checks failed. Check models, dependencies and settings.",
  graphPersistenceFailed:
    "Saving the graph failed and it was rolled back. Check data directory permissions and disk space.",
  graphMemoryFailed:
    "Insufficient resources for a warm swap. Stop devices and try a cold swap.",
  graphRejected: "New graph rejected; not active",
  graphRolledBack: "New graph not active; rolled back or safely muted",
  graphWaiting: "Waiting for graph activation and stability verification",
  draftSaved:
    "Configuration saved. The running route is unchanged; use Validate and apply to activate edits.",
  deviceLevels: "Live device levels",
  deviceLevelsHint:
    "Raw input and actual playback · RMS fill, peak marker · −60 to 0 dBFS",
  deviceLevelsStopped:
    "Start audio devices to see levels. No additional microphone stream is opened. Levels clear when stopped or disconnected.",
  levelDevice: "Device",
  levelPeak: "Peak",
  levelClip: "CLIP",
  parameterPresets: "Parameter presets",
  presetHint:
    "Link a shared preset to {target}. Edits appear in module settings and every linked node. Save parameters, then update live parameters or apply the graph. Unlink to edit independently.",
  selectPreset: "Select named preset",
  presetIncompatibleShort: "Unavailable",
  loadPreset: "Load into current selection",
  refreshPresets: "Refresh presets",
  managePresets: "Manage all presets",
  newPresetName: "New preset name",
  saveAsPreset: "Create and link parameter preset",
  renamePreset: "Preset name",
  updatePreset: "Overwrite preset with current parameters",
  deletePreset: "Delete preset",
  presetSecretsHint:
    "Credentials remain local to each node and are never shared through presets. Models, embeddings and recordings are not copied into presets.",
  presetLoaded: "Loaded into {target}. Save and apply the graph.",
  presetSaved: "Preset saved.",
  presetDeleted: "Preset deleted. Unlinked independent parameters remain.",
  presetNameExists:
    "This module already has a preset with that name. Choose another name.",
  presetConflict:
    "Another window changed this preset. Nothing was saved and your edits remain. Create a new preset or reopen the configuration to load the latest values.",
  presetIncompatible:
    "These settings do not match the target module version. Save a preset using valid current settings.",
  presetVoiceUnavailable:
    "The preset's voice identity is unavailable. Select another identity and save again.",
  presetLibraryHint:
    "Create, link and edit shared presets in node parameters or module settings. Rename presets here, or delete them after removing all links.",
  presetModuleMissing:
    "Module is not installed. Presets remain manageable; install the module to load them.",
  noPresets:
    "No presets yet. Create one in node parameters or module settings.",
  voices: "Voice identities",
  voicesHint:
    "Voice identities are independent of workspaces and reusable across graphs and nodes. Each identity stores initialization results for each module.",
  voiceIdentity: "Voice identity",
  voiceBindingHint:
    "Choose an identity for this node or module defaults. Changing it clears model overrides; validate and apply the graph to take effect.",
  selectVoice: "Select voice identity",
  newVoiceName: "New voice identity name",
  createVoice: "Create voice identity",
  manageVoices: "Manage voice identities",
  renameVoice: "Rename voice identity: {name}",
  rename: "Rename",
  initializeVoice: "Register or update voice",
  initializeModule: "Select initialization module",
  module: "Module",
  deleteVoice: "Delete voice identity",
  deleteVoiceHint:
    "Permanently delete this identity's embeddings, private models and reference audio. Public models are retained.",
  voiceInUse:
    "This voice identity is referenced by drafts, defaults, applied graphs, presets or jobs. Remove the references and apply the graph first.",
  noVoices: "No voice identities yet. Create one to get started.",
  voiceNotInitialized: "No module has registered a voice yet.",
  artifact_embedding: "Speaker embedding",
  artifact_baked_core: "Private separation model",
  artifact_reference_audio: "Synthesis reference audio",
  independentNodeHint:
    "Nodes can use independent parameters or a shared preset. Linked nodes share non-secret parameters. Module defaults initialize newly added nodes.",
  namedDevices: "Applied graph inputs and outputs",
  deviceStartFailed:
    "Audio device startup failed. Check the connection and device use. Your selection is retained; stop and retry.",
  deviceComFailed:
    "Windows audio thread initialization failed. Restart the service and retry.",
  devicePhase_opening_input: "Opening input",
  devicePhase_opening_output: "Opening output",
  devicePhase_starting_input: "Starting input",
  devicePhase_starting_output: "Starting output",
  useNamedDeviceControls:
    "This graph requires endpoint controls. Bind each input and output below the graph, then select Start endpoint session at the lower right of the canvas.",
  namedDevicesHint:
    "Choose a device for each input and output. Buffered effects and generated speech use separate playback queues, waiting silently for results. Stop discards unplayed content. Stop this session before changing the graph.",
  applyGraphFirst: "Apply a graph before selecting endpoint devices.",
  fileEndpointsOffline:
    "This graph contains a file output or custom metadata source. Use the offline page.",
  namedFilesHint:
    "Files are fed at playback speed and drain their branch at EOF while microphones can continue. Stop the session after playback finishes.",
  fileSourceEnded: "File input ended",
  playbackFinished: "Playback finished",
  endpointFileCleanupFailed:
    "The uploaded file could not be cleaned up. Release any file lock, then stop the session again.",
  runtimeFailureLocation: "Location {location}",
  portContractMismatch:
    "Connected ports use incompatible protocols or versions",
  metadataPacketMismatch:
    "A metadata packet did not match the connected port's protocol",
  legacyMetadataPort:
    "This version leaves the metadata protocol unspecified. The connected port is checked when data arrives.",
  runtimeFailureTime: "Time {time}",
  mergeInputLate:
    "Audio input arrived late. Silence was inserted for that input.",
  mergeOverlayDropped:
    "The mix queue is full. This generated audio was dropped.",
  runtimeFailureGraph: "Graph execution failed",
  runtimeFailureDeadline: "Node processing timed out",
  runtimeFailureBackpressure: "Node processing queue fell behind",
  runtimeFailureInbox: "Node input queue overflowed",
  runtimeFailureMergeOverflow: "Merge ran out of alignment buffer space",
  runtimeFailureMergeMismatch: "Merge inputs differ in timeline or format",
  runtimeFailureGateOverflow: "Gate audio buffer overflowed",
  runtimeFailureCaptureOverflow: "Capture buffer overflowed",
  runtimeFailurePlaybackOverflow: "Playback buffer overflowed",
  runtimeFailureCaptureGap: "Capture timeline was interrupted",
  endpointGraphFailed:
    "The processing graph failed or changed. Stop the session, validate and apply the graph, then start again.",
  deviceRoute: "Endpoint device",
  outputQueue: "Playback queue",
  bufferedPlayback: "Buffered/generated speech playback",
  sendText: "Send text",
  showAllDevices: "Show all audio devices",
  deviceListHint:
    "Only WASAPI devices are listed by default. Enable to include MME, DirectSound and other devices. Saved automatically for all device selectors; saved routes are unchanged.",
  endTextInput: "End this input",
  endTextInputHint:
    "After sending the last text, end this input to drain the remaining audio. Other inputs continue running.",
  textInputEnded:
    "Input ended; queued text and audio will finish. Restart the session to send more text.",
  readCaptions: "Read pending captions",
  startNamedDevices: "Start endpoint session",
  endpointSessionStarted: "Endpoint session started.",
  endpointSessionStopped: "Endpoint session stopped.",
  endpointSessionStartFailed: "Failed to start the endpoint session.",
  endpointSessionStopFailed: "Failed to stop the endpoint session.",
  endpointSessionStartCancelled: "Endpoint session start was cancelled.",
  endpointSessionStopCancelled: "Endpoint session stop was cancelled.",
  deviceCloseFailed: "An error occurred while closing an audio device.",
  audioWorkerStillStopping:
    "The audio worker is still stopping. Try again shortly.",
  graphEndpoints: "Inputs and outputs",
  captureEndpoint: "Microphone input",
  fileInputEndpoint: "Audio file input",
  textInputEndpoint: "Text input",
  playbackEndpoint: "Audio device output",
  fileOutputEndpoint: "Audio file output",
  textOutputEndpoint: "Caption text output",
  namedOffline: "Run files and text by endpoint",
  namedOfflineHint:
    "Choose an audio file or enter text for every input. Download each audio, caption and report result from the job history. Offline runs also bind device endpoints to files.",
  namedOutputs: "Result files",
  automatic: "Automatic",
  unsupportedMetadataSource:
    "This metadata source requires a custom host to supply input.",
  devicePrefillTimeout:
    "Audio processing did not become ready in time. Check the input device and current graph, then retry.",
  deviceLatencyExceeded:
    "Audio was stopped because processing fell too far behind. Reduce demanding modules or check the devices, then retry.",
  deviceOpenTimeout:
    "The audio device timed out while opening. Allow microphone access in any system or security software prompt, then retry. If it still fails, check the device and host interface.",
  deviceOpenFailed:
    "The audio device could not open. Check its connection and routing settings.",
  graphApplied: "Graph applied",

  themes: "WebUI themes",
  themeHint:
    "Select an installed theme or import a ZIP theme package to change colors and styles.",
  dayTheme: "Daylight theme",
  nightTheme: "Night theme",
  masqueradeUnlocked:
    "Masquerade unlocked and applied. You can switch themes anytime in Settings.",
  installTheme: "Install a theme package",
  themeArchive: "Theme ZIP package",
  themePackageHint:
    "Packages contain obliviousmic.theme.json, style.css, LICENSE and optional local images/fonts. SVG supports validated static geometry only.",
  themeSelectBeforeDelete: "Select another theme before uninstalling",
  themeLoadFailed: "The theme could not load. The previous theme was retained.",

  installedModules: "Installed modules",
  installModules: "Install new modules",
  openModuleSettings: "Open settings",
  resetModule: "Reset configuration",
  removeModule: "Delete module",
  resetModuleHint:
    "Restore this profile's module defaults and node parameters; keep voice artifacts.",
  removeModuleHint:
    "Confirm complete deletion of all versions and module data, and remove the module from saved graphs.",
  moduleReset:
    "Module configuration reset and saved. Apply the graph to activate it.",
  moduleRemoved:
    "Module and owned data deleted. Affected graph nodes were removed; reconnect, validate and apply those graphs again.",
  module_in_use:
    "Remove the module from the graph and apply it before deleting the module.",
  moduleReferenced:
    "An active or saved graph, or a task, still uses this module. Release its references first.",
  installedModulesHint:
    "Browse installed modules, manage versions, or add them to your graph.",
  installModulesHint:
    "Browse popular modules, or search official and community packages to install.",
  moduleVersions: "Module versions",
  searchModules: "Search module names",
  searchModulesPlaceholder: "Search module names…",
  clearSearch: "Clear search",
  noThemesFound: "No matching themes found",
  loadingThemes: "Loading theme catalog…",
  refreshThemeCatalog: "Refresh theme catalog",
  noModulesFound: "No matching modules found",
  loadingModules: "Loading module catalog…",
  installCodeHint:
    "Installing or updating a module trusts code from this module source.",
  refreshCatalog: "Refresh module catalog",
  catalogUnavailable:
    "The official catalog is unavailable. Installed modules remain usable",
  installed: "Installed",
  automaticAsset: "Automatically use a matching model",
  initializedAsset: "Initialized model · {name}",
  loadingAssetOptions: "Checking available models…",
  assetOptionsFailed:
    "Cannot load available models. Check the service connection and retry.",
  noUsableAssets:
    "No suitable model. Prepare resources or initialize the selected voice profile.",
  unavailableAsset:
    "The saved model is unavailable for this field or profile. Clear it and choose again.",
  clearAsset: "Clear selection",
  installedModuleVersion: "Installed v{version}",
  updateModuleVersion: "Update to v{version}",
  incompatibleFramework: "Framework update required",
  downloadInstall: "Download and install",

  advancedSettings: "Advanced settings",
  moduleInitialization: "Enroll or prepare",
  speakerModel: "Speaker model",
  separatorTemplate: "Separation template",
  campplusDescription:
    "Recognizes an enrolled speaker and sends open/close decisions to Gate. Includes the public voiceprint model; register your voice once to get started.",
  bsrnnDescription:
    "Extracts an enrolled target speaker from mixed voices. Import an authorized separator template and initialize your voice; template redistribution rights are unconfirmed, so it is not bundled.",
  asrDescription:
    "Transcribes speech locally with timestamps in Chinese, English, Japanese and other languages. Includes MIT-licensed pretrained Whisper Small weights; no cloud key required.",
  differentModulePackage: "Remove the conflicting package first",
  differentModulePackageHint:
    "This installed version has different contents. With multiple versions, remove its references and uninstall this version. For the only version, Delete module also removes module data and related graph nodes.",
  ttsDescription:
    "Converts text to speech using Alibaba Cloud Bailian or Azure Speech. Configure a service key, language and voice; Azure also supports adjustable speaking rate and pitch.",
  subtitlesDescription:
    "Displays recognized, translated or manually entered text in a floating Windows subtitle window. Adjust font size, opacity, position and display duration; no model or voice enrollment required.",
  broadcastDescription:
    "Processes upstream audio through NVIDIA Broadcast for noise removal and enhancement. Requires a compatible installed Broadcast app and NVIDIA GPU; no NVIDIA runtime or models are bundled.",
  publicSpeakerLicense: "Public speaker model · Apache-2.0",
  minimalSetupHint:
    "Import speech to enroll or prepare the current archive. Prepared archives can be reused by multiple parameter tables.",
  setup_configuration_required: "Required settings are missing",
  setup_ready: "Ready to use",
  setup_profile_required: "Create or select a voice profile",
  setup_resources_required: "Models need preparation",
  setup_initialization_required: "Voice initialization required",
  resourceReady: "Ready",
  resourceDownload: "Download required",
  resourceLocal: "Local model required",
  prepareResources: "Prepare public models",
  authorizedTemplate: "Import an authorized template ONNX",
  templateLicenseHint:
    "Public redistribution rights for this template are unresolved. Import only a local model you are authorized to use.",
  initializationAudio: "Suitable WAV / FLAC speech, at least {seconds} seconds",
  initialize: "Initialize voice",
  reinitialize: "Reinitialize voice",

  home: "Home",
  graph: "Processing graph",
  library: "Module library",
  moduleSettings: "Module settings",
  offline: "Offline processing",
  settings: "Settings & support",
  language: "Language",
  workspace: "Local audio workbench",
  graphRuntime: "Graph Runtime v1",
  connected: "Local service connected",
  localConnectionDisconnected: "Local connection disconnected",
  currentGraphReady:
    "main is ready to start or running; preview edits take effect after applying",
  currentGraphNotReady:
    "main is not ready. Check the connection, application state and audio devices.",
  selectLanguage: "Choose your interface language",
  languageHint: "Choose a language. You can change it at any time.",
  continue: "Continue",
  loginTitle: "Connect to your audio workbench",
  loginHint:
    "Open the link printed by the local service, or enter its access token.",
  token: "Local access token",
  login: "Connect",
  loginError: "Use the access token printed when the service starts",
  homeTitle: "Your audio control center",
  homeHint: "Manage devices for the current graph and monitor runtime status.",
  graphTitle: "Build your audio path",
  graphHint:
    "Click two compatible ports on the canvas. Validate the graph before applying it.",
  libraryTitle: "A module for each task",
  libraryHint: "Manage module versions and public model assets.",
  moduleHint:
    "Manage independent parameter tables, reusable models and initialization.",
  offlineTitle: "Bring your graph to audio files",
  offlineHint:
    "Process WAV / FLAC with the current draft and export audio and reports.",
  settingsTitle: "Settings & support",
  settingsHint:
    "Interface preferences, editing history and local usage information.",
  validate: "Validate graph",
  applyGraph: "Apply graph",
  validated: "Validated: the backend negotiated formats and adapters",
  submitted: "Job submitted. Follow its progress in the job list.",
  closeError: "Dismiss error",
  closeNotice: "Dismiss notice",
  save: "Save",
  saved: "Saved",
  saving: "Saving…",
  dirty: "Unsaved changes",
  status: "Runtime status",
  safe: "Safe mute",
  running: "Running",
  stopped: "Prepared / stopped",
  graphRevision: "Graph / stable revision",
  configRevision: "Configuration revision",
  memory: "Process memory",
  buffer: "Device buffer",
  runtimeMetrics: "Runtime metrics",
  cpu: "CPU",
  overruns: "Input overruns",
  underruns: "Output underruns",
  reserved: "Reserved resources",
  node: "Node",
  declaredDelay: "Declared latency",
  serviceTime: "Service time p50 / p95 / p99",
  rtf: "Service RTF p95",
  queue: "Scheduler wait p95 / pending frames",
  metricHint:
    "CPU is summed across logical cores; resource reservations are estimates. Metrics describe this session.",
  globalProfiles: "Global configuration profiles",
  globalProfileHint:
    "Each profile independently stores its graph, device routes, module defaults and stable runtime state.",
  defaultWorkspace: "main",
  newProfile: "New profile name",
  createProfile: "Create profile",
  selectProfile: "Select configuration profile",
  switchProfile: "Switch configuration",
  profileSaved: "Processing graph switched",
  saveConfig: "Save full configuration",
  noProfiles:
    "No configuration profiles yet. Create a new complete configuration.",
  routes: "Audio device routes",
  inputDevice: "Input device",
  outputDevice: "Output device",
  systemDefault: "System default",
  inputRate: "Input sample rate",
  outputRate: "Output sample rate",
  inputChannels: "Input channels",
  outputChannels: "Output channels",
  saveRoutes: "Save routes",
  routesSaved: "Routes saved and device formats negotiated",
  start: "Start",
  stop: "Stop",
  routeHint:
    "Devices open when you click Start. You can use an existing virtual audio output. Stop devices before changing profiles or routes.",
  systemInfo: "Version & system information",
  version: "Software version",
  moduleApi: "Module API",
  os: "Operating system",
  architecture: "Architecture",
  processor: "Processor",
  cores: "Logical cores",
  currentProfile: "Current graph",
  addModules: "Add modules",
  mergeSpareInput: "Connect next input",
  add: "Add to graph",
  dependencyReady: "Dependencies ready",
  missingDependencies: "Missing dependencies",
  preparing_python_dependencies: "Preparing Python dependencies",
  moduleAutomaticDependencies:
    "Installation prepares Python dependencies. See the module guide for models and initialization.",
  moduleDependencyConflict:
    "Module dependencies conflict with the backend environment",
  moduleDependencyVersion:
    "{name} {installed} is installed. The module requires {required}.",
  moduleDependencyImportConflict:
    "{name} conflicts with an existing Python import.",
  moduleDependencyInstallFailed: "Python dependency installation failed",
  moduleDependencyResolutionFailed:
    "Compatible wheels could not satisfy the requirements",
  moduleDependencyVenvRequired:
    "Automatic dependency installation requires a backend virtual environment",
  moduleRequirementsInvalid: "Invalid Python requirements in this module",
  moduleWheelhouseInvalid: "Invalid wheel in this module package",
  modulePythonIncompatible: "Python version is incompatible with this module",
  modulePythonVersion:
    "Current Python is {version}. The module requires {required}.",
  modulePythonBundleInvalid:
    "The module's bundled Python environment is unusable",
  moduleBundledPythonMissingDependencies:
    "Bundled Python {version} is missing {dependencies}. Use a complete package.",
  moduleMissingPythonDependencies:
    "Python {version} needs {dependencies}. Follow the repository instructions and restart the backend before trying again.",
  actions: "Actions",
  quickParameters: "Node parameters",
  closeQuickParameters: "Close quick node parameters",
  chooseNode: "Select a node",
  updateHot: "Update live parameters",
  hotPending: "Live parameters queued for the next processing call or request",
  liveParametersUnknown: "Checking module status. Please wait.",
  liveParametersInactive:
    "No module is active. Save the draft, apply the graph and start devices before updating live parameters.",
  liveParametersNotApplied:
    "This node is not in the active graph. Apply the graph first.",
  liveParametersSwitching:
    "The graph is switching. Wait for it to finish before updating live parameters.",
  parameterRevision: "Parameter revision",
  reprepareHint:
    "Save parameters persists parameters and preset links. Save and update live parameters also updates active Live fields. Other fields require stopping devices and applying the graph.",
  deleteNode: "Delete node",
  clickPorts: "Click a port, then a compatible port to connect. Esc cancels.",
  wiring: "Connecting",
  cancelWiring: "Cancel connection",
  deleteHint: "Select nodes or edges and press Delete; Ctrl+Z undoes edits.",
  graphCounts: "{nodes} nodes · {edges} connections",
  draft: "Draft",
  saveDraft: "Save draft",
  exportJson: "Export JSON",
  importJson: "Import JSON",
  warm: "Warm swap · keep old graph",
  cold: "Cold swap · safe mute first",
  policy: "Graph switch policy",
  undo: "Undo",
  redo: "Redo",
  compileReport: "Compilation & format negotiation",
  moduleDefaults: "Module defaults",
  instance: "Node instance",
  saveDefaults: "Save module defaults",
  defaultsHint:
    "Defaults apply to new nodes in this configuration profile; existing nodes can be configured separately.",
  fullParameters: "Full parameters",
  detailedActions: "Module actions",
  profileArtifacts: "Profile artifacts",
  noArtifacts: "No artifacts for this module in this profile yet",
  select: "Select…",
  hot: "Live",
  reprepare: "Apply graph",
  submitting: "Submitting…",
  enrollmentAudio: "Enrollment audio · WAV / FLAC",
  enroll: "Enroll voice",
  bake: "Bake separation model",
  validateArtifact: "Validate current archive",
  installModule: "Install a local module bundle",
  trustedHint:
    "Module code runs with local process permissions. Only install ZIP bundles you trust.",
  trust: "I trust this module code",
  moduleArchive: "Module ZIP bundle",
  activate: "Activate",
  uninstall: "Uninstall",
  current: "Active",
  importAsset: "Import a public model asset",
  publicModel: "Public ONNX model",
  assetHint:
    "SHA-256, source and license are required. Private enrollment models belong to profiles.",
  chooseAudio: "Choose audio, run the current draft",
  fileHint: "Negotiate formats, resample and drain module tails automatically.",
  chooseFile: "Choose a WAV / FLAC file",
  audioFile: "Offline audio file",
  originalKept: "The original file stays on your computer",
  outputFormat: "Output format",
  runOffline: "Run offline processing",
  jobs: "Jobs",
  jobsHint: "Background tasks · uncommitted jobs can be cancelled",
  noJobs: "No jobs yet. Submit a graph or audio file when ready.",
  cancel: "Cancel",
  downloadAudio: "Audio",
  downloadReport: "Report",
  undoLimit: "Maximum undo steps",
  undoHint:
    "Graph history affects drafts only. Ctrl+Z inside a field keeps its native text editing behavior.",
  runtimeDiagnostics: "Runtime diagnostics and logs",
  openHealth: "Open diagnostics",
  logRetention: "Session logs to keep",
  logRetentionHint:
    "The current session counts. Saving a lower limit immediately deletes older logs beyond the limit.",
  supportText:
    "Choose devices and check status on Home. Manage parameter tables and voice enrollment/model preparation in Module settings. Select, validate, save and apply graphs in the canvas toolbar.",
  licenses: "Third-party licenses",
  localEndpoint: "Local service",
  audioSafety:
    "Runtime failures use safe mute. Check job errors and module configuration before applying the graph again.",
  connectionLost:
    "Status connection lost. Reconnecting automatically; backend audio processing is unaffected.",
  jobQueued: "Queued",
  jobRunning: "Running",
  jobCompleted: "Completed",
  jobFailed: "Failed",
  jobCancelled: "Cancelled",
  graphJob: "Graph transaction",
  offlineJob: "Offline processing",
  deviceStart: "Start devices",
  deviceStop: "Stop devices",
  installJob: "Module installation",
  assetJob: "Asset import",
  errorNode: "Node does not exist",
  errorPort: "Port does not exist",
  errorType: "Port types do not match",
  errorProducer: "An input accepts only one producer; use Merge",
  errorCycle: "Connection would create a cycle",
  staleWorkspace:
    "The current processing graph changed. Reload it before editing.",
  conflict: "Configuration revision conflict. Reload the configuration.",
  stopBeforeSwitch: "Stop devices before switching processing graphs",
  busySwitch: "Wait for the current job or graph transaction before switching",
  reload: "Reload processing graph",
  reloadGraphConfirm:
    "Processing graph, device route, or parameter table changes are unsaved. Discard these changes and reload?",
  endpointHint: "Input/output endpoints are managed by Home routes",
  ttsCredentialsRejected:
    "Cloud speech authentication failed. Check the key and its region.",
  ttsRateLimited:
    "Cloud speech rate limit reached. Check the quota before retrying manually.",
  ttsServiceUnavailable:
    "Cloud speech connection failed or timed out. Check the network and service.",
  ttsAudioInvalid: "Cloud speech did not return valid audio.",
  ttsTextLimit: "Synthesis text is empty or exceeds the length limit.",
  ttsQwenModel: "Bailian speech model",
  ttsQwenVoice: "Bailian voice",
  ttsQwenWorkspace: "Bailian workspace ID (optional)",
  ttsQwenModelHint:
    "Qwen-Audio-TTS models automatically use WebSocket; Qwen3-TTS-Flash and other HTTP models use HTTP.",
  ttsQwenVoiceHint:
    "Use a system or cloned voice supported by this model. Leave blank for its default voice; voices cannot be mixed across models.",
  ttsQwenWorkspaceHint:
    "Optional dedicated workspace domain. Leave blank for the standard regional domain.",
  ttsQwenWorkspaceInvalid:
    "Invalid Bailian workspace ID. Use lowercase letters, digits or hyphens, or leave blank.",
  ttsAudioLimit:
    "Generated audio exceeds the duration or transfer limit. Shorten the text or check the maximum audio duration.",
  ttsRequestRejected:
    "Speech service rejected the request. Check the model, voice, region and API compatibility.",
  cloudRequestSkipped:
    "Request failed and output was skipped. The graph continues; you can send another message",
  cloudRequestFailed:
    "Cloud request failed. Check service settings or your connection",
  cloudFailedRequests: "{count} failed requests",
  savingDeviceBindings: "Saving device selections…",
  deviceBindingsSaved: "Device selections saved to the current graph.",
  deviceBindingsAutoSave:
    "Device selections are saved automatically to this graph and remain bound after restart or list reordering.",
  deviceRoutesBusy:
    "Stop devices and wait for pending graph/device tasks before changing selections",
  deviceBindingsChanged:
    "Device selections or the current graph changed elsewhere. Refresh and select again",
  workbenchTitle: "Live audio workbench",
  parameterTargetLufs: "Target loudness",
  parameterOutputGain: "Output gain",
  parameterInferenceSilence: "Inference silence floor",
  parameterAzureVoice: "Azure voice",
  workbenchStartFirst: "Start an endpoint session to open the workbench",
  workbenchAudio: "Audio processing",
  workbenchSpeech: "Speech and text",
  workbenchParameters: "Live parameters",
  workbenchAllFields: "All {count} parameters",
  workbenchCurrentParameters: "Current runtime settings",
  workbenchPresetNeedsApply: "Reapply required",
  workbenchUnsaved: "Differs from the saved configuration",
  workbenchEmpty: "The current session has no modules with live parameters.",
  workbenchNoVisible:
    "The current configuration has no applicable live parameters.",
  workbenchExactValue: "Exact value for {label}",
  workbenchGraphTarget: "Save to current graph",
  workbenchTemporaryOnly: "Session changes only",
  workbenchNoSaveTarget:
    "The saved node, version or preset differs from the running graph. Only live changes are available.",
  workbenchCounts: "{apply} nodes to switch · {save} nodes to save",
  workbenchPending: "Queued for the next input.",
  workbenchApplied: "The changes are active in this session.",
  workbenchSaved:
    "Saved. Apply the processing graph again to load these settings.",
  workbenchApply: "Switch live parameters now",
  workbenchSave: "Save current settings",
  workbenchConfirmPreset:
    "Overwrite the edited fields in {names}? Graphs using these presets will read the changes the next time they are applied.",
  workbenchSharedConflict:
    "Multiple nodes set different values for a field in the same preset. Match the values before saving.",
  workbenchRevisionConflict:
    "The running settings have changed or an update is queued. Read the current values and try again.",
  workbenchSessionChanged: "The endpoint session has stopped or changed.",
  workbenchInvalidValues:
    "Check the indicated parameters and their allowed ranges.",
  workbenchInvalidJson: "Enter JSON matching this parameter's type.",
  workbenchReload: "Read current live values",
};
export default en;
