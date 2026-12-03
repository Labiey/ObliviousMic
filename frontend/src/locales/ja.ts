import zh from "./zh-CN";
const ja: Record<keyof typeof zh, string> = {
  moduleEnvironmentReady:
    "ローカルの依存ライブラリと必要なモデルの準備が完了しています。",
  moduleEnvironmentPending: "ローカル実行環境の準備が完了していません。",
  moduleEnvironmentDependencies:
    "不足またはバージョン不一致の依存ライブラリ：{dependencies}。インストール後はバックエンドを再起動してください。",
  moduleEnvironmentResources:
    "モジュール設定で必要なモデルをインポートまたは準備してください。",
  moduleEnvironmentInitialization:
    "利用可能な声紋登録または書き込み済みモデルの設定がありません。",
  moduleEnvironmentConfiguration:
    "利用可能なモデル設定がありません。パラメータ表を確認してください。",
  moduleEnvironmentUnavailable:
    "このバージョンを読み込めませんでした。依存関係を確認してバックエンドを再起動してください。",
  moduleEnvironmentScope:
    "ローカル依存関係とモデルのみを確認し、API 認証情報やクラウド接続は検証しません。利用可能な設定が一つあれば準備完了とし、個別ノードは処理グラフで検証します。",
  moduleAuthorDirect: "作者の申告：追加準備なしでインストールできます。",
  moduleAuthorPreparation: "作者の申告：追加の準備が必要です。",
  moduleAuthorUndeclared: "追加準備の要否は作者から申告されていません。",
  moduleFrameworkWarning:
    "本体は作者が申告した対応範囲外です（≥ {min}、< {max}）。注意表示のみで、インストールや実行は制限しません。",
  moduleDeclarationOnly:
    "この表示は作者の申告と本体のバージョン範囲のみを示し、ローカル依存関係の確認や安全性の審査結果ではありません。",
  modulePreparationInstructions:
    "モジュールの README に従って依存ライブラリやモデルを準備してください。依存ライブラリの手動インストール後はバックエンドを再起動してからモジュールをインストールしてください。",
  moduleOpenRepository: "モジュールの GitHub リポジトリを開く",
  moduleRemovalCleanupPending:
    "モジュールは削除されましたが、一部のファイルを削除できませんでした。バックエンドを再起動すると処理を再開します。",
  uninstallModuleVersion: "このバージョンをアンインストール",
  uninstallModuleVersionHint:
    "このバージョンのコードのみ削除し、パラメーター表・モデル情報・共有資産を保持します。",
  moduleLastVersionHint:
    "バージョンが1つだけの場合はアンインストールできません。完全に削除するには「モジュールを削除」を使用してください。",
  moduleRemovalCurrentGraph:
    "編集中のグラフにこのモジュールが含まれています。削除を続けますか？",
  moduleRemovalConfirm: "このモジュールを完全に削除しますか？",
  moduleRemovalDataWarning:
    "モジュールのデータは保持されません。全バージョンのコード、パラメーター表、声紋情報、専用モデルを完全に削除します。保存済みの全グラフから対応ノードと接続線を削除し、該当する適用済みグラフを無効化して実行中のセッションを停止します。他のモジュールが使用する共有資産は保持します。",
  moduleRemovalVersions: "削除するバージョン：{versions}",
  moduleRemovalGraphs: "影響を受けるグラフ",
  moduleRemovalMainInvalidated: "preview のノードを削除、main を無効化",
  moduleRemovalPreviewCleaned: "preview のノードを削除",
  moduleRemovalShared:
    "他のモジュールが使用する公開資産 {count} 件を保持します。",
  moduleRemovalChecking: "モジュールのデータとグラフの参照を確認中…",
  moduleRemovalContinue: "はい、完全に削除",
  moduleRemovalFailed:
    "削除を完了できませんでした。エラーを確認して再試行してください。",
  moduleRemovalChanged:
    "モジュールまたはグラフが変更されました。更新された内容を確認して、もう一度確定してください。",
  moduleNotRemovable:
    "インストールパッケージではないため、このモジュールは削除できません。",
  moduleRemovalSharedPrivate:
    "他のモジュールが個人データを共有しているため、完全に削除できません。",
  graphAutoResampling: "自動リサンプリング",
  graphFormatsApplied: "サンプルレート · 適用済み",
  graphFormatsPreview: "サンプルレート · 下書き",
  graphFormatsHint:
    "ポートに交渉済みレートを表示します。リサンプリングする接続線の矢印は、低レート側で広く、高レート側で狭く配置されます。線を選択すると詳細を表示します。下書きはプレビューで、起動時に実際の形式へ更新します。",
  graphFormatsPending: "サンプルレート · 未交渉",
  packageSearchPlaceholder: "名前・説明・キーワード・公開者を検索…",
  packagePopular: "人気",
  packageAvailableCatalog: "閲覧できるカタログ",
  packageSearchResults: "検索結果",
  packageLoadMore: "さらに読み込む",
  packageRetry: "再試行",
  packageCached: "キャッシュを使用中 · 更新 {time}",
  packageCatalogEmpty:
    "人気カタログを取得できません。キーワード検索または再試行してください。",
  packageCatalogFallback:
    "人気カタログを取得できません。以下の結果は引き続き閲覧できます。",
  packageCatalogUpdated: "カタログ更新 {time}",
  searchPageSize: "検索のページ件数",
  searchPageSizeHint:
    "モジュールとテーマの次回検索・再表示から適用されます。検索中のページ件数は変わりません。",
  searchThemes: "テーマを検索",
  findThemes: "新しいテーマをインストール",
  packageSearchExpired:
    "検索の有効期限が切れました。更新して再検索してください。",
  packageSelectionChanged:
    "公開パッケージが変更されました。更新して選び直してください。",
  packageSourceConflict:
    "同じ ID のパッケージが別の配布元またはインストール済みパッケージと競合するため、上書きできません。",
  packageRateLimited:
    "GitHub のリクエストが制限されています。表示済みの結果は保持されます。後ほど再試行してください。",
  packageSearchLimit:
    "GitHub の検索範囲の上限に達しました。キーワードを絞り込んでください。",
  packageIntegrityFailed:
    "パッケージが宣言内容と一致しないため、インストールを中止しました。",
  packageSearchUnavailable:
    "リクエストを完了できませんでした。表示済みの結果は保持されます。再試行してください。",
  packageInstallJob: "パッケージのインストール",
  packageInstalling: "インストール中…",

  moduleUpdateAll: "すべて最新版に更新",
  moduleCleanupOld: "古いモジュールを一括削除",
  moduleUpdateAllHint:
    "インストール済みの公式モジュールを更新します。クリックすると公式リポジトリのコードを信頼します。未導入のモジュールは追加しません。",
  moduleCleanupHint:
    "最新版、有効な版、グラフが参照する版を残します。未使用の古いコードのみ削除し、モデルとパラメータ表は保持します。",
  moduleMaintenanceHint:
    "更新してもグラフに固定されたバージョンは変わりません。削除時は有効な版と参照中の版を保持し、モデルとパラメータ表には影響しません。",
  moduleMaintenanceBusy:
    "バックグラウンドタスクが実行中です。完了後に操作できます。",
  moduleUpdateSummary:
    "更新 {count} 件 · スキップ {skipped} 件 · 失敗 {failed} 件",
  moduleCleanupSummary:
    "旧版を {count} 件削除 · 保持 {skipped} 件 · 失敗 {failed} 件",
  moduleMaintenanceDetails: "処理の詳細",
  moduleCleanupActive: "現在有効なバージョンのため保持",
  moduleCleanupReferenced: "グラフまたは実行中の経路が参照しているため保持",
  moduleUpdateNoSource: "公式の更新元がないためスキップ",
  moduleUpdateNewerInstalled: "ローカルの版が新しいためダウングレードしません",
  moduleMaintenanceFailed:
    "操作に失敗しました。依存関係、ネットワーク、ファイル権限を確認してください",
  moduleBatchUpdateFailed:
    "一部の更新に失敗しました。成功した更新は保持されます。タスクの詳細を確認してください。",
  manageModule: "モジュール管理",
  moduleVersionCount: "{count} バージョン",
  installedBuiltin: "内蔵",
  installedLocalPackage: "ローカルモジュール",
  installedModuleDescriptionFallback:
    "独立したパラメータ表を持つ拡張モジュールです。グラフに追加して使用できます。",
  installedDelayDescription:
    "指定したミリ秒数だけ音声を遅延させ、経路のタイミングを調整します。",
  installedGateDescription:
    "制御指示で音声を滑らかに開閉します。発話開始の保護と指示タイムアウトに対応します。",
  installedMergeDescription:
    "連続音声の時刻を合わせ、音声合成などの結果が届いたときに混合します。入力端子は接続に応じて増えます。",
  installedVolumeDescription:
    "音量を直接調整し、滑らかなリアルタイム変更とピークリミッターに対応します。",
  installedLoudnessDescription:
    "目標ラウドネスに合わせてゲインを自動調整し、出力ピークを制限します。",
  updating_modules: "インストール済みモジュールを更新中",
  themeCustomize: "現在のテーマをカスタマイズ",
  themeCustomizeHint:
    "設定はテーマごとに保存され、新旧バージョンで共有されます。空欄または「テーマに従う」で元のスタイルを使用します。保存前にプレビューできます。音声処理には影響しません。",
  themeInherit: "テーマに従う",
  themeSettingsLoading: "テーマ設定を読み込み中…",
  themeSaveAppearance: "外観を保存",
  themePreviewChanges: "変更をプレビュー",
  themeCancelPreview: "プレビューを解除",
  themeRestoreDefaults: "初期設定に戻す",
  themePreviewHint:
    "未保存の外観をプレビュー中です。解除するか、このページを離れると保存済みの外観に戻ります。",
  themeSettingsSaved:
    "外観を保存して適用しました。再読み込み後も保持されます。",
  theme_setting_invalid:
    "テーマ設定が無効です。色形式、数値範囲、画像の選択を確認してください。",
  theme_settings_conflict:
    "別のページで設定が変更されました。設定ページを開き直してから保存してください。",
  volumeModuleName: "音量調整",
  delayModuleName: "音声遅延",
  gateModuleName: "音声ゲート",
  mergeModuleName: "音声ミックス",
  loudnessModuleName: "ラウドネス均一化",
  parameterVolume: "音量",
  volumeExact: "音量の数値入力",
  volumeActualGain: "振幅ゲイン",
  volumeSmoothing: "ゲイン移行時間",
  volumeLimiterEnabled: "先読みリミッターを有効化",
  volumeLookahead: "先読み時間",
  volumePeakCeiling: "出力ピーク上限",
  volumeLimiterAttack: "リミッターのアタック",
  volumeLimiterRelease: "リミッターのリリース",
  volumeMappingHint:
    "0 はミュート、1 は元の音量。ゲイン = 音量^1.67。2 と 5 は理論上の知覚音量で約 2 倍・5 倍です。実際の聞こえ方は音声と機器に依存します。表示は変換ゲインで、制限時は最終ゲインが下がる場合があります。",
  volumeSmoothingHint:
    "リアルタイム変更時、現在のゲインから新しい値へ滑らかに移行します。既定は 20 ms、0 は即時変更です。",
  volumeLimiterHint:
    "サンプルピークの既定上限は −1 dBFS。先読み時間分の遅延が加わります。後段にリミッターがある場合は無効にして二重処理を避けられます。",
  volumeModuleDescription:
    "target_lufs を自動追従する音量均衡とは別の、固定音量調整モジュールです。スライダーか数値で調整して保存します。再生中は「保存してリアルタイム更新」で滑らかに反映します。",
  catalogCampplusName: "声紋認識 · CAM++",
  catalogBsrnnName: "目標話者分離 · BSRNN",
  catalogWhisperName: "音声認識 · Whisper",
  catalogBroadcastName: "音声ノイズ除去 · NVIDIA Broadcast",
  catalogDenoiseName: "汎用音声ノイズ除去 · DPDFNet",
  catalogTtsName: "音声合成",
  catalogSubtitlesName: "フローティング字幕",
  catalogAsrApiName: "クラウド音声認識",
  catalogLatestVersion: "最新バージョン",
  catalogNotInstalled: "未インストール",
  downloadCertificateFailed:
    "ダウンロード先の証明書を検証できません。システム証明書、プロキシ、HTTPS 検査ソフトを確認してください。",
  downloadTlsFailed:
    "ダウンロードの TLS 接続に失敗しました。ネットワーク、プロキシ、セキュリティソフトを確認してください。",
  downloadTimeout:
    "ダウンロードの接続または読み取りがタイムアウトしました。再試行するか、公式 ZIP を手動でインポートしてください。",
  downloadDnsFailed:
    "ダウンロード先の名前を解決できません。ネットワークと DNS 設定を確認してください。",
  downloadConnectionFailed:
    "ダウンロード先に接続できません。ネットワーク、プロキシ、ファイアウォールを確認してください。",
  downloadHttpError:
    "ダウンロードサーバーがエラーを返しました。後で再試行するか、公式 Releases の ZIP をインポートしてください。",
  asrApiDescription:
    "OpenAI互換サービス、Azure Speech、Alibaba Cloud 百錬で音声を認識し、区間ごとに確定テキストを出力します。モデルのダウンロードは不要で、キーと地域または接続先を設定します。",
  asrApiBailianKey: "百錬 API キー",
  asrApiBailianRegion: "百錬リージョン",
  asrApiBailianModel: "百錬認識モデル",
  asrApiBailianBaseUrl: "百錬カスタム URL",
  asrApiBailianITN: "数値表記の正規化（ITN）",
  asrApiBailianRegionInvalid:
    "北京またはシンガポールを選び、同じリージョンの API キーを使用してください。",
  asrApiBailianEndpointInvalid:
    "百錬の公式またはワークスペース HTTPS URL（/compatible-mode/v1）を指定してください。",
  asrApiAzureLanguage: "Azure の認識言語",
  asrApiMaxSegment: "音声区間の最大長",
  asrApiSilence: "送信までの無音時間",
  asrApiMinimumSpeech: "最短音声時間",
  asrApiSilenceLevel: "区間分割の無音しきい値",
  asrApiCredentialsRejected:
    "音声サービスの認証に失敗しました。キー、リージョンと権限を確認してください。",
  asrApiRateLimited:
    "音声サービスの制限に達しました。時間を置くか割り当てを確認してください。",
  asrApiUnavailable:
    "音声サービスに接続できないかタイムアウトしました。ネットワークと URL を確認してください。",
  asrApiKeyRequired:
    "有効な API キーを入力してください。認証不要のローカルサーバーでは空欄にできます。",
  asrApiModelRequired: "サービスで利用できる音声認識モデルを入力してください。",
  asrApiEndpointInvalid:
    "音声サービスの URL が無効です。外部は HTTPS、ローカルは HTTP を使用でき、認証情報やクエリは含めません。",
  asrApiRedirectRejected:
    "リダイレクトされました。正しいエンドポイントを直接入力してください。",
  asrApiRegionInvalid: "Azure Speech リソースのリージョンを確認してください。",
  asrApiLanguageInvalid: "認識サービスと言語の設定を確認してください。",
  asrApiAudioInvalid: "音声形式またはサンプル値が無効です。",
  asrApiResponseInvalid:
    "音声サービスから無効または大きすぎる結果が返されました。",
  asrApiRequestRejected:
    "音声認識が拒否されました。URL、モデル、サービスの設定を確認してください。",
  parameterMode: "処理モード",
  parameterDenoiseMix: "ノイズ除去の混合比率",
  parameterDenoiseMixHint:
    "1 はノイズ除去音声、0 は元の音声。中間値で原音を残せます。実行中も変更できます。",
  denoiseDescription:
    "人声を保ちながら環境ノイズをローカルで抑えます。軽量・強化の2モードと48 kHz用 DPDFNet ONNX モデルを同梱し、声の登録やクラウドキーは不要です。",
  refreshAudioDevices: "音声デバイス一覧を更新",
  refreshingAudioDevices: "音声デバイスを更新中…",
  refreshAudioDevicesStopHint:
    "音声セッションを停止してからデバイス一覧を更新してください。",
  refreshAudioDevicesFailed:
    "音声デバイスを更新できませんでした。再試行してください。",
  deviceSelectionRequired:
    "デバイスの識別情報がありません。一度選び直して保存してください。",
  deviceAmbiguous:
    "同名のデバイスを識別できません。システム設定で別々の名前を付けてください。",
  deviceDisconnected:
    "選択した音声デバイスが切断されました。再接続してから開始してください。",
  audioDeviceUnavailable:
    "デバイスが切断されたか特定できません。再選択してください。",
  audioDevicesRefreshed: "音声デバイス一覧を更新しました",

  soundboardDiscardRefresh: "未保存の変更を破棄して更新",
  soundboardTitle: "効果音再生",
  soundboardOverlap: "重ねて再生する",
  soundboardFade: "フェードイン・アウト時間（ms）",
  soundboardFadeHint:
    "0 で無効。200 の場合、先頭 200 ms で音量を 0% から 100% へ直線的に上げ、自然終了時は逆に 0% へ下げます。再生ごとに適用し、短い音声で区間が重なる場合は低い音量を使います。範囲は 0–10000 ms。保存後、セッションの再開で反映されます。Esc は即時停止します。",
  soundboardFadeInvalid: "0–10000 の整数でミリ秒数を入力してください。",
  soundboardOverlapHint:
    "オフでは新しい再生が現在の音声を置き換えます。オンではキーを押すたびに先頭から追加再生します。同時再生は最大 8 件で、上限時の追加操作は無視します。保存し、セッションを再開すると反映されます。",
  soundboardEscapeHint:
    "再生・読み込み中に Esc を押すとすべて停止します。待機中は Esc を妨げません。Esc は停止専用のため再生キーには設定できません。",
  soundboardHint:
    "共有の効果音一覧を管理します。保存後、グラフへ追加してセッションを開始します。キーで再生し、任意で重ねて再生できます。Esc ですべて停止します。",
  soundboardNew: "音声項目を作成",
  soundboardRename: "音声項目の名前を変更",
  soundboardDelete: "音声項目を削除",
  soundboardName: "名前",
  soundboardNewHint:
    "名前を入力し、ショートカットと音声ファイルを設定してください。",
  soundboardDeleteHint:
    "「{name}」の再生項目のみを削除します。元の音声ファイルは削除しません。",
  soundboardSelect: "項目を選択してください",
  soundboardDuplicate:
    "名前またはショートカットが重複しています。別の設定にしてください。",
  soundboardEntryLimit: "音声項目は最大64件です。",
  soundboardHotkey: "ショートカット",
  soundboardPath: "音声ファイル",
  soundboardChooseFile: "開く…音声を選択",
  soundboardRecordHotkey: "「{name}」の再生キーを記録",
  soundboardHotkeySaveHint:
    "リセットして保存するとキーを解除します。一覧の下で設定を保存すると、次回のセッションから反映されます。",
  soundboardEmpty: "音声項目はありません。「新規」で追加してください。",
  soundboardReload: "一覧を更新",
  soundboardReadyHint: "設定したキーで再生します。待機中は無音です。",
  soundboardAudioUnavailable:
    "ファイルが存在しないか読み込めません。WAV、FLAC、MP3、OGG を選択してください。",
  soundboardStopBeforeEdit:
    "一覧を保存する前に効果音の端点セッションを停止してください。",
  soundboardLibraryChanged:
    "別の画面で一覧が変更されました。更新してください。",
  soundboardPickerUnavailable:
    "ファイル選択画面を開けません。Python/Tk を確認してください。",
  soundboardPickerBusy:
    "ファイル選択画面が既に開いています。完了またはキャンセルしてください。",
  soundboardHotkeyUnavailable:
    "再生キーを登録できません。Windows の権限やセキュリティ通知を確認してください。",
  soundboardShortcutConflict:
    "効果音とテキスト入力のキーが重複しています。変更してください。",
  soundboardDuplicateSource:
    "効果音入力はグラフに1個だけ追加し、出力を分岐してください。",
  soundboardCallbackFailed:
    "音効をグラフに送れないため停止しました。診断情報は保持されています。",
  applicationAudioCallbackFailed:
    "アプリ音声をグラフに送れないため停止しました。診断情報は保持されています。",
  soundboardPlaybackFailed:
    "音声再生に失敗しました。セッションを再起動してください。",
  soundboardEntriesInvalid:
    "効果音の設定が無効です。名前・パス・キーを確認してください。",
  nativeHotkeyStarting: "ネイティブ記録に接続中…",
  nativeHotkeyListening: "ネイティブ記録中：キーを押してください",
  nativeHotkeyStopped: "記録を停止しました。保存するか、再記録してください。",
  nativeHotkeyRetry: "再記録",
  nativeHotkeyUnavailable:
    "ネイティブ記録を開始できません。権限やセキュリティソフトの通知を確認して再試行してください。",
  nativeHotkeyWindows: "ネイティブショートカット記録には Windows が必要です。",
  nativeHotkeyBusy:
    "別の記録ウィンドウがキーボードを使用しています。閉じてから再試行してください。",
  recordOverlayHotkey: "表示／非表示ショートカットを記録",
  recordHotkey: "キーを記録",
  resetHotkey: "リセット",
  hotkeyUnset: "未設定",
  hotkeyPressKeys: "新しいキーの組み合わせを押してください",
  hotkeyRecordArea: "ショートカット記録エリア",
  hotkeyRecordHint:
    "ネイティブ記録中になったらキーを押してください。Ctrl+T、Ctrl+W も記録できます。Esc で取消、ウィンドウ切替または30秒で停止します。",
  hotkeyResetHint:
    "リセットして保存すると無効になります。ノードへの保存後、グラフを保存・適用すると反映されます。",
  hotkeyUnsupported:
    "修飾キーと英字・数字・Space・Tab・Enter・` の組み合わせ、または F1～F24 を使用してください。",
  applicationAudioEndpoint: "アプリ音声入力",
  applicationAudioHint:
    "選択したアプリと子プロセスの音声を取得します。Merge、ASR、音声出力へ接続できます。システム全体の音声には自動切替しません。",
  applicationAudioSwitch: "今すぐ取得先を切替",
  applicationAudioSwitched: "このセッションの対象を切り替えました。",
  applicationAudioCapturing: "取得中",
  applicationAudioWaiting: "アプリを待機中 · 無音出力",
  applicationAudioLiveHint:
    "切替は現在のセッションに即時反映されます。次回も使用するには、グラフのノード設定で選択して現在の設定を保存してください。",
  applicationAudioSwitchFailed:
    "切替に失敗しました。グラフと端点セッションを確認してください。",
  applicationAudioNotRunning:
    "このアプリ音声入力は停止中です。端点セッションを開始してください。",
  applicationAudioApplication: "対象アプリ",
  applicationAudioChoose: "アプリを選択",
  applicationAudioRefresh: "アプリ一覧を更新",
  applicationAudioSessionHint:
    "音声セッションのあるアプリを表示します。見つからない場合は一度音声を再生してから更新してください。複数のインスタンスは PID で区別できます。",
  applicationAudioManual: "アプリまたはプロセスを手動指定",
  applicationAudioPidHint: "0 はアプリを自動検索",
  applicationAudioSaveHint:
    "グラフに保存します。未選択または対象が利用不可でも無音で開始します。自動検索ではアプリ起動後に接続します。",
  applicationAudioRouteHint: "グラフのノード設定でアプリを選択",
  applicationAudioRequiresWindows:
    "Windows 11 またはビルド 20348 以降が必要です。",
  applicationAudioListFailed:
    "アプリの音声セッションを取得できません。再度更新してください。",
  applicationAudioSettingsInvalid:
    "設定が無効です。実行ファイル名と PID を確認してください。",
  applicationAudioRequired: "有効なアプリが未選択です。無音を出力しています。",
  applicationAudioMissing:
    "アプリが未起動、または指定 PID が終了しました。無音で対象を待機しています。",
  applicationAudioAmbiguous:
    "同名アプリが複数あります。ノード設定で PID を指定してください。",
  applicationAudioFeedback:
    "フィードバック防止のため、この ObliviousMic または祖先プロセスは取得できません。",
  applicationAudioOpenFailed:
    "アプリ音声を開けません。対象アプリ、権限、セキュリティソフトの通知を確認してください。",
  applicationAudioOpenTimeout:
    "アプリ音声の開始がタイムアウトしました。権限やセキュリティソフトの通知を確認してください。",
  applicationAudioDisconnected:
    "アプリの終了または取得切断により、無音で再接続を待機しています。",
  translationEngineKey: "API キー／トークン／アクセスキー ID",
  translationEngineSecret: "API シークレット",
  translationEngineAppId: "アプリケーション ID",
  translationBaiduInterface: "Baidu API 種別",
  translationDeeplPlan: "DeepL プラン",
  translationTencentRegion: "Tencent リージョン",
  translationEngineResponseInvalid:
    "Web 翻訳の応答を解析できません。仕様変更や認証要求の可能性があります。他のエンジンまたは公式 API を選択してください。",
  translationLanguageUnsupported:
    "このエンジンは選択した翻訳先言語に対応していません。他のエンジンを選択してください。",
  translationModuleName: "テキスト翻訳",
  translateDescription:
    "音声認識やテキスト入力を中国語・英語・日本語などへ翻訳します。キー不要のWeb翻訳、翻訳API、OpenAI互換サービスに対応し、字幕や音声合成へ接続できます。",
  translationSourceLanguage: "翻訳元の言語",
  translationTargetLanguage: "翻訳先の言語",
  translationFinalOnly: "確定した文のみ翻訳",
  translationSkipSameLanguage: "翻訳先と同じ言語なら翻訳を省略",
  translationSkipSameLanguageHint:
    "同じ言語の原文を翻訳サービスに送信せず後続へ渡します。指定した元言語、上流の言語情報、ローカル判定の順で確認します。短文や判定が不確かな場合は通常どおり翻訳します。簡体字と繁体字は区別します。",
  translationApiKey: "API キー",
  translationBaseUrl: "サービスの URL",
  translationModel: "モデル名",
  translationSourceHint:
    "auto は上流の認識言語を利用し、不明の場合はサービスに判定を任せます。",
  translationFinalHint:
    "有効を推奨。無効時は途中の修正ごとに翻訳し、通信回数や料金が増えます。TTS は確定文のみ読み上げます。",
  translationBaseHint:
    "互換 API の URL（通常 /v1 で終わる）を指定します。ローカルは HTTP、クラウドは HTTPS。",
  translationKeyRequired:
    "翻訳サービスの有効な API キーを入力してください。ローカル互換サービスは空欄にできます。",
  translationEndpointInvalid:
    "ローカルはループバック、クラウドは HTTPS を使用し、URL に認証情報やクエリを含めないでください。",
  translationModelRequired:
    "翻訳サービスで利用可能なモデル名を入力してください。",
  translationRegionInvalid:
    "Azure Translator のリージョンを確認してください。グローバルリソースは空欄にできます。",
  translationLanguageInvalid: "有効な翻訳サービスと言語を選択してください。",
  translationCredentialsRejected:
    "翻訳の認証または権限が拒否されました。Azure Translator と Speech/TTS の権限は異なる場合があります。",
  translationRateLimited:
    "翻訳の利用上限またはレート制限です。割当量を確認し、後で再試行してください。",
  translationUnavailable:
    "翻訳サービスに接続できないかタイムアウトしました。URL、ネットワーク、ローカルサービスを確認してください。",
  translationResponseInvalid:
    "翻訳結果が無効、途中終了、または大きすぎるため出力しませんでした。",
  translationTextLimit:
    "文が空または文字数上限を超えています。上流の文を短くしてください。",
  translationRequestRejected:
    "翻訳が拒否されました。モデル、言語、サービス設定を確認してください。",
  overlayEnabled: "フローティングウィンドウを有効化",
  overlayOpacity: "不透明度",
  overlayWidth: "幅",
  overlayHeight: "最大の高さ",
  overlayX: "横位置",
  overlayY: "縦位置",
  overlayFontSize: "文字サイズ",
  overlayLanguage: "ウィンドウの言語",
  overlayHotkey: "表示／非表示のショートカット",
  overlayHideAfterSend: "送信後に非表示",
  overlayStartHidden: "起動時に非表示",
  overlayClickThrough: "マウス操作を透過",
  overlayMaxSentences: "保持する文の数",
  overlayDisplaySeconds: "字幕の保持時間",
  overlayHotkeyHint:
    "クリックしてキーを記録します。リセットして保存すると無効になります。実行中に押すと表示／非表示を切り替え、該当キーを他のアプリに渡しません。",
  overlayXHint: "-1 は水平方向の中央です。それ以外はデスクトップ座標です。",
  overlayYHint: "-1 は画面下部に配置します。",
  overlayClickThroughHint:
    "マウス操作を背面へ渡します。無効時はタイトルで移動、右下でサイズ変更できます。",
  overlayDisplaySecondsHint:
    "0 は最近の文を更新まで保持します。それ以外は各文の表示秒数です。",
  overlayHideAfterSendHint:
    "入力が受理された後に非表示にします。ショートカットで再表示できます。",
  showTextOverlay: "ウィンドウを表示",
  hideTextOverlay: "ウィンドウを隠す",
  textOverlaySettingsHint:
    "設定は現在の処理グラフに保存します。検証・適用後にセッションを開始してください。Enter で送信、Esc で非表示。",
  textOverlayUnavailable:
    "ウィンドウを開けません。Windows と Python/Tk を確認してください。",
  textOverlayHotkeyInvalid:
    "Ctrl/Alt/Shift/Win と一つのキー、または F1～F24 を指定してください。",
  textOverlayHotkeyDuplicate:
    "同じグラフの入力ウィンドウと字幕ウィンドウには異なるショートカットを指定してください。",
  textOverlayHotkeyFailed:
    "ショートカットを登録できません。権限またはキーを確認してください。",
  textOverlaySettingsInvalid: "サイズ、不透明度、保持文数の設定が無効です。",
  textOverlayNotRunning: "ウィンドウを有効にしてセッションを開始してください。",
  textOverlayWindowLimit:
    "一つのグラフで有効にできるウィンドウは最大 8 個です。",

  parameterNumericRange: "{min}～{max} の範囲で有効な数値を入力してください。",
  audioBurstMemoryBudgetExceeded:
    "音声バッファが 128 MiB のメモリ上限を超えています。発話の長さ、出力チャンネル数または出力デバイス数を減らしてください。",
  ttsAzureProsodyInvalid:
    "Azure の話速は 0.5～2.0 倍、ピッチは 0.5～2.0 倍で指定してください。",
  parameterAzureRate: "話速",
  parameterAzurePitch: "ピッチ",
  parameterAzureRateHint:
    "1.0 は元の話速です。小さい値で遅く、大きい値で速くなります。変更後は検証して適用してください。",
  parameterAzurePitchHint:
    "1.0 は元のピッチです。小さい値で低く、大きい値で高くなります。対応状況は選択した音声によって異なります。",

  parameterOnsetProtection: "語頭保護",
  parameterOnsetProtectionHint:
    "初期値 200 ms、0 で無効、10 ms 単位で調整します。ゲート処理前の音声を保持し、開く判定時に未再生の語頭を通します。同じ長さの出力遅延が生じます。変更後はグラフを再適用してください。",
  identityOnsetBuffering: "語頭保護バッファを準備中。一時的に無音を出力します",
  identityOnsetBuffer: "語頭保護 {ms} ms · バッファ {buffered} ms",
  identityControlTimeout: "制御信号が途絶え、タイムアウトで閉じました",
  identityDecisionTrue: "本人判定を通過",
  identityDecisionFalse: "本人判定を不通過",
  parameterDelay: "音声遅延",
  parameterControlTimeout: "制御信号のタイムアウト",
  parameterOpenThreshold: "開くしきい値",
  parameterCloseThreshold: "閉じるしきい値",
  parameterOpenHold: "開く条件の保持時間",
  parameterCloseHold: "閉じる条件の保持時間",
  parameterMinOpen: "最短開放時間",
  parameterMinClose: "最短閉鎖時間",
  parameterEmaOpen: "信頼度上昇の平滑化係数",
  parameterEmaClose: "信頼度下降の平滑化係数",
  parameterFastScore: "高速開放スコア",
  parameterFastEnergy: "高速開放の最低入力レベル",
  parameterVeto: "拒否しきい値",
  parameterSilenceEnergy: "無音で閉じるレベル",
  parameterSilenceDuration: "無音の保持時間",
  parameterFadeIn: "開く時のフェードイン",
  parameterFadeOut: "閉じる時のフェードアウト",
  parameterDelayHint:
    "実際のサンプルレートでフレーム数に換算します。語頭保護には Gate の前に配置します。同じ長さの出力遅延が生じます。",
  parameterControlTimeoutHint:
    "0 は最後の指令を維持します。それ以外では、true の繰り返しを含む新しい指令で時間を更新し、途絶えると閉じます。",
  parameterOpenThresholdHint:
    "閉じるしきい値より大きい類似度です。下げると通しやすくなります。平滑化・拒否・保持時間も有効です。",
  parameterCloseThresholdHint:
    "開くしきい値より小さくします。上げると閉じやすくなります。差をつけると頻繁な切替を抑えられます。",
  parameterFastScoreHint:
    "有効値は開くしきい値以下に制限します。高速開放には最低入力レベルも必要です。",
  parameterVetoHint:
    "有効値は閉じるしきい値未満に制限します。拒否チャネルがこの値を下回ると開きません。",
  identityNoReading: "判定待ち",
  identityConfidence: "本人の音声信頼度 · CAM++",
  identityConfidenceHint:
    "適用済みグラフの判定を表示します。マイクは追加で開きません。スコアは確率ではなく類似度です。線は現在の CAM++ のしきい値です。",
  identityStopped: "経路が停止中、または監視接続が切れています。",
  identityNotInGraph: "適用済みグラフに CAM++ ノードがありません。",
  identityWaiting: "新しい声紋判定を待機中",
  identityRawScore: "声紋の生スコア",
  identitySmoothed: "平滑化した信頼度",
  identityEnergy: "入力エネルギー",
  identityNoGate:
    "Gate に直接接続されていません。信頼度と本人判定を表示します。",
  identityGateOpen: "開いています",
  identityGateClosed: "閉じています",
  identityLowConfidence: "開く条件を満たす信頼度に達していません",
  identityVeto: "低い声紋スコアで拒否されました",
  identitySilence: "低エネルギーが続き、無音条件で閉じました",
  identityTimeout: "声紋判定が期限に間に合わず、遅延ポリシーを適用しました",
  identityManualOpen: "制御信号で開きます",
  identityManualClosed: "制御信号で閉じます",
  identityAttack: "しきい値に到達し、開くまでの待機条件を確認中",
  identityVetoScore: "拒否チャネル",
  identityOpenThreshold: "開く",
  identityCloseThreshold: "閉じる",

  deleteModelArchive: "モデルアーカイブを削除",
  deleteModelArchiveHint:
    "「{name}」を削除しますか？他のアーカイブが使っていない専用ファイルを削除します。公開モデルと他のモジュールのアーカイブは残ります。表・グラフ・実行中タスクから参照されている場合は削除できません。",
  modelArchiveInUse:
    "パラメータ表・グラフ・実行中タスクから参照されています。該当する表で別のアーカイブを選択して保存し、デバイスを停止してグラフを適用し、タスク完了後に削除してください。",
  modelArchives: "モデルアーカイブ",
  selectedModelArchive: "現在のモデルアーカイブ",
  modelArchivesHint:
    "モジュール単位で管理し、バージョン間で共有します。実行パラメータとは別に保存します。",
  newModelArchive: "モデルアーカイブを新規作成",
  renameModelArchive: "モデルアーカイブの名前を変更",
  modelArchiveName: "アーカイブ名",
  newModelArchiveHint:
    "空のアーカイブを作成し、音声で登録・準備します。既存のモデルは変更されません。",
  archiveReady: "準備済み",
  archiveNotInitialized: "未初期化",
  unavailableModelArchive: "利用できません。選択または新規作成してください",
  archiveContains: "種類：{kind}",
  archiveReferenceHint:
    "現在のパラメータ表が選択したアーカイブを参照します。下の「設定を保存」で選択を保存します。内容の変更は他の参照元にも影響します。",
  validateArchiveHint:
    "ファイル整合性と形式を確認します。録音・再準備は行いません。結果はタスク履歴に表示されます。",
  advancedModelSources: "詳細：モデルの取得元を指定",
  advancedModelSourcesHint:
    "通常は変更不要です。手動指定は自動選択より優先されます。現在のアーカイブとの一致を確認してください。",
  closeConfigurationDialog: "ウィンドウを閉じる",
  newConfiguration: "新規",
  deleteConfiguration: "削除",
  copyConfiguration: "コピー",
  copyNamedGraph: "処理グラフ「{name}」をコピー",
  copyGraphHint:
    "保存済みのグラフを「分支 · 元の名前」という独立したグラフとしてコピーします。自動で切り替え・適用はしません。",
  createConfiguration: "作成",
  confirmRename: "名前を保存",
  confirmDelete: "削除する",
  closeManager: "完了",
  parameterTableName: "パラメータ表の名前",
  renameParameterTableTitle: "パラメータ表の名前変更",
  renameProcessingGraph: "処理グラフの名前変更",
  deleteGraphTitle: "処理グラフの削除",
  newParameterTableHint:
    "モジュールの既定値から新しいパラメータ表を作成します。",
  newProcessingGraphHint:
    "マイク入力から音声出力に直結する新しい処理グラフを作成します。",
  deleteParameterTableHint:
    "パラメータ表「{name}」を削除しますか？登録した声とモデルファイルは保持されます。",
  deleteGraphHint:
    "処理グラフ「{name}」を削除しますか？モジュールのパラメータ表とモデルファイルは保持されます。",
  renameConfigurationHint:
    "「{name}」の新しい名前を入力してください。設定とリソースは変更しません。",
  manageGraphsHint:
    "保存済みの設定を独立したグラフにコピーできます。リンク済みのモジュールパラメータ表は引き続き共有されます。現在のグラフは別のグラフに切り替えてから削除してください。",
  currentGraphBadge: "使用中",
  deleteNamedGraph: "処理グラフ「{name}」を削除",
  configurationNameExample: "例：普段の通話",

  reusableInitialization: "登録・準備済みのリソースを再利用",
  currentTableInitialization: "このパラメータ表で新しいリソースを初期化",
  cannotDeleteActiveGraph: "別のグラフに切り替えてから削除してください。",
  runtimeConflict:
    "実行中のグラフが変更されました。状態を更新して再実行してください。",
  stopBeforeApply:
    "「検証して適用」の前に音声デバイスを停止してください。設定だけの保存は可能です。現在の経路は変更していません。",
  saveCurrentConfiguration: "現在の設定を保存",
  saveLayout: "配置を保存",
  saveLayoutHint:
    "今回の位置変更はデバイス停止やモデル再読み込みなしで保存できます。他の未適用変更は検証・適用が必要です。",
  previewLayoutEditing: "配置が未保存",
  graphState: "グラフの状態",
  graphMainState: "main · 安定グラフ",
  previewEditing: "未保存の変更あり",
  previewApplying: "保存済み・検証中",
  previewChecking: "状態を確認中",
  previewMatchesMain: "main と一致",
  previewSaved: "保存済み・未適用",
  mainApplying: "検証・適用中",
  mainApplied: "適用済み",
  mainNotApplied: "未適用",
  liveParametersStopped:
    "main は適用済みですが、デバイスは停止中です。リアルタイム更新にはデバイスを開始してください。",
  previewStateHint: "編集中の下書きです。保存だけでは音声経路は変わりません。",
  mainStateHint:
    "適用に成功した安定グラフです。適用失敗時は元の内容を保ちます。",
  previewOffline: "下書きをオフライン処理",
  previewChangedDuringApply:
    "モデル準備中に下書きまたはパラメータ表が変更されました。適用を中止し、main は変更していません。最新の設定を確認して再試行してください。",
  saveCurrentConfigurationHint:
    "音声処理中も、現在のグラフとデバイス経路、およびグラフが参照するパラメータ表の変更を保存できます。",
  validateAndApply: "検証して適用",
  validateAndApplyHint:
    "変更を保存し、グラフ検証・モデル読み込み・経路切り替えを行います。先にデバイスを停止してください。",
  nodeUpdateAvailable: "新しいバージョン · v{version}",
  nodeModuleUnavailable: "モジュールを使用できません",
  nodeVersionMismatch:
    "ノード {node} は v{current}、インストール済みは v{installed} です。更新時に新しいパラメータ表を作成し、対応する設定・認証情報を引き継ぎ、廃止された項目を除きます。このノードのみ更新後、接続を確認して検証・適用してください。",
  nodeUpgradeFailed:
    "ノードを更新できませんでした。ローカル接続を確認して再試行してください。",
  nodeUpgradeIncompatible:
    "廃止されたサービスなど、新版に対応しない値があります。このノードに対応する表を選択または作成してから更新してください。",
  upgradeNodeVersion: "このノードを v{version} に更新",
  nodeVersionUpdated:
    "下書きのノードと新しいパラメータ表を更新しました。接続を確認して「検証して適用」を実行してください。",
  saveAndApply: "保存して適用",
  deleteProcessingGraph: "別のグラフを削除",
  newProcessingGraph: "グラフを新規作成",
  processingGraphName: "グラフ名",
  manageGraphs: "グラフ管理",
  currentProcessingGraph: "現在のグラフ",
  moduleTableHint:
    "各表は設定を個別に保存します。新規表はモジュールの初期値から作成します。",
  nodeTableHint:
    "変更は同じ表を使う全ノードに反映します。異なる設定には別の表を作成してください。",
  tableSettingsSaved:
    "保存しました。即時更新またはグラフの検証と適用で動作に反映します。",
  saveSettings: "設定を保存",
  lastParameterTable: "最後のパラメータ表は削除できません。",
  deleteParameterTable: "表を削除",
  renameParameterTable: "表の名前",
  newParameterTable: "表を新規作成",
  newParameterTableName: "新しい表の名前",
  selectParameterTable: "パラメータ表",
  parameterTables: "パラメータ表と設定",
  presetLinkIncompatible:
    "このグラフの表とノード固定版に互換性がありません。ノードを更新するか互換性のある表を選び、検証して適用してください。変更は保存済みで、実行経路は切り替えていません。",
  presetLinkUnavailable:
    "リンク先のプリセットを利用できません。更新表示するか、リンクを解除して保存してください。",
  presetInUse:
    "保存済みグラフが参照しています。別の表を選び、保存して適用してから削除してください。",
  presetCreatedLinked:
    "プリセットを作成してリンクしました。「パラメータを保存」でリンクを保存してください。",
  presetLinked:
    "プリセットにリンクしました。リンク中のノードに編集を共有します。「パラメータを保存」で保存してください。",
  unlinkedParameters: "独立パラメータ（リンクなし）",
  parametersSavedHot:
    "保存しました。同じプリセットにリンクした実行中ノードの即時更新を予約しました。他のパラメータにはグラフ適用が必要です。",
  saveAndUpdateHot: "保存して実行中のパラメータを更新",
  livePresetSwitchHint:
    "表の選択や値の変更後、「保存して実行中のパラメータを更新」で次の処理に反映します。実行中のリクエストは元の設定で完了します。",
  livePresetRequiresReprepare:
    "この表には再準備が必要な設定が含まれます。デバイスを停止して検証・適用してください。現在の実行グラフは変更されません。",
  saveParameters: "パラメータを保存",
  jobTimeLocal: "ローカル時刻、秒単位",
  jobCreatedAt: "送信",
  jobStartedAt: "開始",
  jobFinishedAt: "終了",
  jobLegacyRecordedAt: "旧ファイルの記録時刻（送信時刻は不明）",
  jobTimeUnknown: "この旧記録には時刻がありません",
  privateModelUnavailable:
    "選択したモデルはこの音声IDの専用モデルではありません。model_assetをクリアし、自動選択を使用してください。公開templateは初期化専用です。",
  graphApplyFailed:
    "グラフの適用に失敗しました。新しい下書きは未適用です。タスクの詳細を確認してください。",
  graphValidationFailed:
    "グラフ構造または設定が無効です。接続とパラメーターを確認してください。",
  graphResourceFailed:
    "モデルまたはリソースの検証に失敗しました。音声IDとモデルを確認してください。",
  graphPrepareFailed:
    "モジュールの準備または正常性確認に失敗しました。モデル、依存関係、設定を確認してください。",
  graphPersistenceFailed:
    "グラフの保存に失敗し、元に戻しました。書き込み権限と空き容量を確認してください。",
  graphMemoryFailed:
    "新旧グラフを同時に準備するリソースが不足しています。デバイスを停止しコールド切り替えを試してください。",
  graphRejected: "新しいグラフは拒否され、未適用です",
  graphRolledBack: "新しいグラフは未適用です。復元または安全なミュート状態です",
  graphWaiting: "適用と安定性確認を待っています",
  draftSaved:
    "現在の設定を保存しました。実行経路は変わりません。「検証して適用」で変更を反映します。",
  deviceLevels: "デバイスのリアルタイムレベル",
  deviceLevelsHint:
    "元の入力と実際の再生出力 · 塗りはRMS、マーカーはピーク · −60〜0 dBFS",
  deviceLevelsStopped:
    "音声デバイスを開始すると表示します。追加のマイク接続は行いません。停止や切断時はレベルをクリアします。",
  levelDevice: "デバイス",
  levelPeak: "ピーク",
  levelClip: "クリップ",
  parameterPresets: "パラメータープリセット",
  presetHint:
    "「{target}」に共有プリセットをリンクします。編集はモジュール設定とリンク中の全ノードに反映されます。保存後、即時更新またはグラフ適用で動作に反映してください。解除後は独立して編集できます。",
  selectPreset: "名前付きプリセットを選択",
  presetIncompatibleShort: "使用不可",
  loadPreset: "現在の選択に読み込む",
  refreshPresets: "プリセットを更新表示",
  managePresets: "すべてのプリセットを管理",
  newPresetName: "新しいプリセット名",
  saveAsPreset: "プリセットを作成してリンク",
  renamePreset: "プリセット名",
  updatePreset: "現在の設定でプリセットを上書き",
  deletePreset: "プリセットを削除",
  presetSecretsHint:
    "認証情報はノードごとに保存され、共有されません。モデル、声紋、録音はプリセットにコピーされません。",
  presetLoaded:
    "「{target}」に読み込みました。グラフを保存して適用してください。",
  presetSaved: "プリセットを保存しました。",
  presetDeleted:
    "プリセットを削除しました。リンク解除済みの独立パラメータは維持されます。",
  presetNameExists:
    "このモジュールには同名のプリセットがあります。別の名前を指定してください。",
  presetConflict:
    "別の画面でプリセットが変更されました。今回は保存せず、編集内容を保持しています。新規プリセットを作成するか、構成を開き直してください。",
  presetIncompatible:
    "対象モジュールのバージョンに対応しない設定です。有効な設定で保存し直してください。",
  presetVoiceUnavailable:
    "参照先の音声プロフィールを使用できません。音声を選択し直して保存してください。",
  presetLibraryHint:
    "ノードのパラメータとモジュール設定で同じプリセットを編集します。ここでは名前変更と、全リンク解除後の削除ができます。",
  presetModuleMissing:
    "モジュールが未インストールです。管理は可能ですが、読み込みにはインストールが必要です。",
  noPresets:
    "プリセットがありません。ノードのパラメータかモジュール設定で作成してください。",
  voices: "音声プロフィール",
  voicesHint:
    "音声プロフィールは全体構成から独立しており、複数のグラフやノードで使用できます。モジュールごとの初期化結果を個別に保存します。",
  voiceIdentity: "音声プロフィール",
  voiceBindingHint:
    "このノードまたはモジュールの初期設定に使う音声を選びます。変更するとモデルの上書き設定が解除され、グラフの保存と適用後に反映されます。",
  selectVoice: "音声プロフィールを選択",
  newVoiceName: "新しい音声プロフィール名",
  createVoice: "音声プロフィールを作成",
  manageVoices: "音声プロフィールを管理",
  renameVoice: "音声プロフィールの名前変更：{name}",
  rename: "名前変更",
  initializeVoice: "音声を登録・更新",
  initializeModule: "初期化モジュールを選択",
  module: "モジュール",
  deleteVoice: "音声プロフィールを削除",
  deleteVoiceHint:
    "この音声の声紋、専用モデル、参照音声を完全に削除します。公開モデルは保持されます。",
  voiceInUse:
    "下書き、初期設定、適用済みグラフ、プリセット、またはタスクがこの音声を参照しています。参照を解除してグラフを適用してください。",
  noVoices: "音声プロフィールがありません。新しく作成してください。",
  voiceNotInitialized: "音声を登録したモジュールはありません。",
  artifact_embedding: "声紋",
  artifact_baked_core: "専用分離モデル",
  artifact_reference_audio: "音声合成の参照音声",
  independentNodeHint:
    "独立パラメータか共有プリセットを選べます。同じプリセットにリンクしたノードは認証情報以外を共有します。初期設定は新しいノードに使われます。",
  namedDevices: "適用済みグラフの入力と出力",
  deviceStartFailed:
    "音声デバイスの開始に失敗しました。接続や使用状況を確認してください。選択は保持されています。停止して再試行してください。",
  deviceComFailed:
    "Windows 音声スレッドの初期化に失敗しました。サービスを再起動してください。",
  devicePhase_opening_input: "入力を開く",
  devicePhase_opening_output: "出力を開く",
  devicePhase_starting_input: "入力を開始",
  devicePhase_starting_output: "出力を開始",
  useNamedDeviceControls:
    "このグラフには端点ごとの操作が必要です。グラフの下で各入出力を設定し、キャンバス右下の「入出力セッションを開始」を選択してください。",
  namedDevicesHint:
    "各入出力のデバイスを選択してください。バッファ処理と合成音声は独立した再生キューを使い、結果が届くまで無音で待機します。停止すると未再生の内容を破棄します。グラフを変更する前にセッションを停止してください。",
  applyGraphFirst: "デバイスを選択する前にグラフを適用してください。",
  fileEndpointsOffline:
    "このグラフにはファイル出力または専用メタデータ入力があります。オフライン画面で実行してください。",
  namedFilesHint:
    "ファイルを再生速度で入力し、終端でその分岐の残りを処理します。マイクは継続できます。再生終了後にセッションを停止してください。",
  fileSourceEnded: "ファイル入力終了",
  playbackFinished: "再生終了",
  endpointFileCleanupFailed:
    "アップロードファイルを削除できませんでした。ファイルの使用を解除してから、再度セッションを停止してください。",
  runtimeFailureLocation: "発生箇所 {location}",
  portContractMismatch:
    "接続されたポートのプロトコルまたはバージョンが一致しません",
  metadataPacketMismatch: "受信データが接続先ポートのプロトコルと一致しません",
  legacyMetadataPort:
    "このバージョンはメタデータのプロトコルを宣言していません。受信時に接続先ポートの要件を検証します。",
  runtimeFailureTime: "発生時刻 {time}",
  mergeInputLate: "音声入力が遅延したため、この入力を一時的に無音で補いました",
  mergeOverlayDropped:
    "ミックスの待ち行列がいっぱいのため、この生成音声は再生されませんでした",
  runtimeFailureGraph: "処理グラフの実行に失敗しました",
  runtimeFailureDeadline: "ノードの処理がタイムアウトしました",
  runtimeFailureBackpressure: "ノードの処理待ちキューが滞留しました",
  runtimeFailureInbox: "ノードの入力キューがあふれました",
  runtimeFailureMergeOverflow: "音声ミックスの同期バッファがあふれました",
  runtimeFailureMergeMismatch: "音声ミックスの入力時刻または形式が一致しません",
  runtimeFailureGateOverflow: "音声ゲートのバッファがあふれました",
  runtimeFailureCaptureOverflow: "入力バッファがあふれました",
  runtimeFailurePlaybackOverflow: "再生バッファがあふれました",
  runtimeFailureCaptureGap: "入力のタイムラインが途切れました",
  endpointGraphFailed:
    "処理グラフが失敗または変更されました。セッションを停止し、グラフを検証して適用してから再開してください。",
  deviceRoute: "入出力デバイス",
  outputQueue: "再生キュー",
  bufferedPlayback: "バッファ処理／合成音声の再生",
  sendText: "テキストを送信",
  showAllDevices: "すべての音声デバイスを表示",
  deviceListHint:
    "既定では WASAPI デバイスのみを表示します。有効にすると MME、DirectSound なども表示します。すべてのデバイス選択に自動保存・適用され、保存済みルートは変更しません。",
  endTextInput: "この入力を終了",
  endTextInputHint:
    "最後のテキストを送信してから入力を終了すると、残りの音声を再生します。他の入力は継続します。",
  textInputEnded:
    "入力は終了しました。送信済みテキストと音声の処理は続きます。再入力するにはセッションを再起動してください。",
  readCaptions: "保留中の字幕を読む",
  startNamedDevices: "入出力セッションを開始",
  endpointSessionStarted: "入出力セッションを開始しました。",
  endpointSessionStopped: "入出力セッションを停止しました。",
  endpointSessionStartFailed: "入出力セッションを開始できませんでした。",
  endpointSessionStopFailed: "入出力セッションを停止できませんでした。",
  endpointSessionStartCancelled: "入出力セッションの開始をキャンセルしました。",
  endpointSessionStopCancelled: "入出力セッションの停止をキャンセルしました。",
  deviceCloseFailed: "音声デバイスを閉じる際にエラーが発生しました。",
  audioWorkerStillStopping:
    "音声処理スレッドを停止中です。しばらくしてから再試行してください。",
  graphEndpoints: "入力と出力",
  captureEndpoint: "マイク入力",
  fileInputEndpoint: "音声ファイル入力",
  textInputEndpoint: "テキスト入力",
  playbackEndpoint: "音声デバイス出力",
  fileOutputEndpoint: "音声ファイル出力",
  textOutputEndpoint: "字幕テキスト出力",
  namedOffline: "入力ごとにファイルとテキストを実行",
  namedOfflineHint:
    "各入力に音声ファイルまたはテキストを指定してください。完了後、ジョブ履歴から各音声・字幕・レポートをダウンロードできます。オフライン実行ではデバイスの入出力もファイルに割り当てます。",
  namedOutputs: "結果ファイル",
  automatic: "自動",
  unsupportedMetadataSource: "このメタデータ入力には専用のホストが必要です。",
  devicePrefillTimeout:
    "音声処理の準備がタイムアウトしました。入力デバイスと現在の処理グラフを確認して、再試行してください。",
  deviceLatencyExceeded:
    "音声処理の遅延が大きくなったため停止しました。負荷の高いモジュールを減らすかデバイスを確認して、再試行してください。",
  deviceOpenTimeout:
    "オーディオデバイスを開く操作がタイムアウトしました。システムやセキュリティソフトの確認画面でマイクへのアクセスを許可して再試行してください。解決しない場合はデバイスとインターフェースを確認してください。",
  deviceOpenFailed:
    "オーディオデバイスを開けません。接続と経路設定を確認してください。",
  graphApplied: "グラフを適用しました",

  themes: "WebUI テーマ",
  themeHint:
    "インストール済みテーマを選択するか、ZIP テーマを読み込んで配色やスタイルを変更できます。",
  dayTheme: "日中テーマ",
  nightTheme: "夜間テーマ",
  masqueradeUnlocked:
    "Masquerade を解放して切り替えました。設定でいつでもテーマを変更できます。",
  installTheme: "テーマをインストール",
  themeArchive: "テーマ ZIP パッケージ",
  themePackageHint:
    "obliviousmic.theme.json、style.css、LICENSE、任意のローカル画像やフォントを含みます。SVG は検証済みの静的な図形のみ対応します。",
  themeSelectBeforeDelete: "削除する前に別のテーマに切り替えてください",
  themeLoadFailed:
    "テーマを読み込めませんでした。以前のテーマは保持されています。",

  installedModules: "インストール済みモジュール",
  installModules: "新しいモジュールをインストール",
  openModuleSettings: "設定を開く",
  resetModule: "設定をリセット",
  removeModule: "モジュールを削除",
  resetModuleHint:
    "現在のプロファイルの既定値とノード設定を復元します。声紋データは保持されます。",
  removeModuleHint:
    "確認後に全バージョンとモジュールのデータを削除し、保存済みグラフから対応ノードを削除します。",
  moduleReset:
    "設定をリセットして保存しました。処理グラフを適用すると有効になります。",
  moduleRemoved:
    "モジュールと専用データを削除しました。該当グラフを再接続し、検証・適用してください。",
  module_in_use: "グラフからモジュールを外して適用してから削除してください。",
  moduleReferenced:
    "実行中・保存済みのグラフまたはタスクがこのモジュールを使用しています。先に参照を解除してください。",
  installedModulesHint:
    "モジュールの設定やバージョンを管理し、処理グラフに追加できます。",
  installModulesHint:
    "人気モジュールを閲覧するか、公式・コミュニティのパッケージを検索してインストールできます。",
  moduleVersions: "モジュールのバージョン",
  searchModules: "モジュール名を検索",
  searchModulesPlaceholder: "モジュール名を検索…",
  clearSearch: "検索をクリア",
  noThemesFound: "一致するテーマがありません",
  loadingThemes: "テーマ一覧を読み込み中…",
  refreshThemeCatalog: "テーマ一覧を更新",
  noModulesFound: "一致するモジュールがありません",
  loadingModules: "モジュール一覧を読み込み中…",
  installCodeHint:
    "モジュールをインストールまたは更新すると、この配布元のコードを信頼したものとして扱います。",
  refreshCatalog: "モジュール一覧を更新",
  catalogUnavailable:
    "公式モジュール一覧を取得できません。インストール済みモジュールは使用できます。",
  installed: "インストール済み",
  automaticAsset: "対応するモデルを自動で使用",
  initializedAsset: "初期化済みモデル · {name}",
  loadingAssetOptions: "使用可能なモデルを確認中…",
  assetOptionsFailed:
    "使用可能なモデルを取得できません。サービス接続を確認してください。",
  noUsableAssets:
    "対応するモデルがありません。リソースの準備または選択した音声プロファイルの初期化を行ってください。",
  unavailableAsset:
    "保存済みモデルはこの項目またはプロファイルでは使用できません。選択をクリアしてください。",
  clearAsset: "選択をクリア",
  installedModuleVersion: "v{version} インストール済み",
  updateModuleVersion: "v{version} に更新",
  incompatibleFramework: "フレームワークの更新が必要です",
  downloadInstall: "ダウンロードしてインストール",
  advancedSettings: "詳細設定",
  moduleInitialization: "登録・準備",
  speakerModel: "話者モデル",
  separatorTemplate: "音声分離テンプレート",
  campplusDescription:
    "登録した話者の声を判定し、Gate に開閉指示を送ります。公開声紋モデルを同梱しており、一度の声の登録で使えます。",
  bsrnnDescription:
    "混合音声から登録した目標話者の声を抽出します。利用権のある分離テンプレートの導入と声の初期化が必要です。テンプレートは再配布許諾が未確認のため同梱していません。",
  asrDescription:
    "中国語・英語・日本語などの音声をローカルでタイムスタンプ付きテキストに変換します。MITライセンスの学習済み Whisper Small モデルを同梱し、クラウドキーは不要です。",
  differentModulePackage: "競合するパッケージを先に削除",
  differentModulePackageHint:
    "同じバージョンの内容が異なります。複数バージョンがある場合は参照を外して対象バージョンをアンインストールしてください。1つだけの場合は「モジュールを削除」が必要で、専用データと関連ノードも削除されます。",
  ttsDescription:
    "Alibaba Cloud 百錬または Azure Speech でテキストを音声に変換します。サービスキー・言語・声を設定でき、Azure では速度と音程も調整できます。",
  subtitlesDescription:
    "音声認識・翻訳・手入力のテキストを Windows の最前面字幕に表示します。文字サイズ・透明度・位置・表示時間を調整でき、モデルや声の登録は不要です。",
  broadcastDescription:
    "上流の音声を本機の NVIDIA Broadcast で処理し、ノイズ除去などを行います。対応する Broadcast と NVIDIA GPU が必要です。実行環境やモデルは同梱していません。",
  publicSpeakerLicense: "公開話者モデル · Apache-2.0",
  minimalSetupHint:
    "音声をインポートし、現在のアーカイブを登録・準備します。準備済みのアーカイブは複数のパラメータ表から参照できます。",
  setup_configuration_required: "必要な設定を入力してください",
  setup_ready: "使用可能",
  setup_profile_required: "音声プロファイルを作成または選択してください",
  setup_resources_required: "モデルの準備が必要です",
  setup_initialization_required: "声の初期登録が必要です",
  resourceReady: "準備完了",
  resourceDownload: "ダウンロードが必要です",
  resourceLocal: "ローカルモデルが必要です",
  prepareResources: "公開モデルを準備",
  authorizedTemplate: "使用権限のある ONNX テンプレートを読み込む",
  templateLicenseHint:
    "このテンプレートの再配布許可は未確認です。使用権限のあるローカルモデルのみ読み込んでください。",
  initializationAudio: "適切な WAV / FLAC 音声、{seconds} 秒以上",
  initialize: "声を登録",
  reinitialize: "声を再登録",
  home: "ホーム",
  graph: "処理グラフ",
  library: "モジュールライブラリ",
  moduleSettings: "モジュール設定",
  offline: "オフライン処理",
  settings: "設定とサポート",
  language: "言語",
  workspace: "ローカル音声ワークベンチ",
  graphRuntime: "Graph Runtime v1",
  connected: "ローカルサービスに接続済み",
  localConnectionDisconnected: "ローカル接続が切断されました",
  currentGraphReady:
    "main は開始可能または実行中です。preview の変更は適用後に反映されます",
  currentGraphNotReady:
    "main は未準備です。接続・適用状態・音声デバイスを確認してください",
  selectLanguage: "表示言語を選択",
  languageHint: "言語を選択してください。後からいつでも変更できます。",
  continue: "続ける",
  loginTitle: "オーディオワークベンチに接続",
  loginHint:
    "起動時に表示されたリンクを開くか、ローカルアクセストークンを入力してください。",
  token: "ローカルアクセストークン",
  login: "接続",
  loginError: "サービス起動時に表示されたアクセストークンを使用してください",
  homeTitle: "オーディオコントロールセンター",
  homeHint: "現在のグラフのデバイスと実行状態を管理します。",
  graphTitle: "音声の処理経路を構築",
  graphHint:
    "キャンバス上の互換性のある二つのポートをクリックして接続します。適用前に検証してください。",
  libraryTitle: "用途に合ったモジュール",
  libraryHint: "モジュールのバージョンと公開モデルを管理します。",
  moduleHint: "独立したパラメータ表、再利用モデルと初期化を管理します。",
  offlineTitle: "音声ファイルをグラフで処理",
  offlineHint:
    "現在の下書きで WAV / FLAC を処理し、音声とレポートを出力します。",
  settingsTitle: "設定とサポート",
  settingsHint: "表示設定、編集履歴、ローカルでの利用情報。",
  validate: "グラフを検証",
  applyGraph: "グラフを適用",
  validated: "検証完了：形式と変換アダプターを確認しました",
  submitted: "タスクを送信しました。タスク一覧で進捗を確認できます。",
  closeError: "エラーを閉じる",
  closeNotice: "通知を閉じる",
  save: "保存",
  saved: "保存済み",
  saving: "保存中…",
  dirty: "未保存の変更",
  status: "実行状態",
  safe: "安全ミュート",
  running: "実行中",
  stopped: "準備済み / 停止中",
  graphRevision: "グラフ / 安定リビジョン",
  configRevision: "構成リビジョン",
  memory: "プロセスメモリ",
  buffer: "デバイスバッファ",
  runtimeMetrics: "実行メトリクス",
  cpu: "CPU",
  overruns: "入力オーバーラン",
  underruns: "出力アンダーラン",
  reserved: "予約リソース",
  node: "ノード",
  declaredDelay: "宣言遅延",
  serviceTime: "処理時間 p50 / p95 / p99",
  rtf: "処理 RTF p95",
  queue: "待機時間 p95 / 保留フレーム",
  metricHint:
    "CPU は全論理コアの合計です。予約リソースは推定値です。メトリクスは現在のセッションを示します。",
  globalProfiles: "構成プロファイル",
  globalProfileHint:
    "各プロファイルはグラフ、デバイス経路、モジュールの既定値、安定した実行状態を独立して保存します。",
  defaultWorkspace: "main",
  newProfile: "新しいプロファイル名",
  createProfile: "プロファイルを作成",
  selectProfile: "構成プロファイルを選択",
  switchProfile: "構成を切り替え",
  profileSaved: "処理グラフを切り替えました",
  saveConfig: "構成全体を保存",
  noProfiles: "プロファイルがありません。新しい構成を作成してください。",
  routes: "オーディオデバイス経路",
  inputDevice: "入力デバイス",
  outputDevice: "出力デバイス",
  systemDefault: "システムの既定値",
  inputRate: "入力サンプルレート",
  outputRate: "出力サンプルレート",
  inputChannels: "入力チャンネル数",
  outputChannels: "出力チャンネル数",
  saveRoutes: "経路を保存",
  routesSaved: "経路を保存し、デバイス形式を確認しました",
  start: "開始",
  stop: "停止",
  routeHint:
    "開始を押すとデバイスが開きます。既存の仮想オーディオ出力を使用できます。プロファイルや経路の変更前に停止してください。",
  systemInfo: "バージョンとシステム情報",
  version: "ソフトウェアバージョン",
  moduleApi: "モジュール API",
  os: "OS",
  architecture: "アーキテクチャ",
  processor: "プロセッサ",
  cores: "論理コア数",
  currentProfile: "現在のグラフ",
  addModules: "モジュールを追加",
  mergeSpareInput: "次の入力を接続",
  add: "グラフに追加",
  dependencyReady: "依存関係の準備完了",
  missingDependencies: "不足している依存関係",
  preparing_python_dependencies: "Python の依存関係を準備中",
  moduleAutomaticDependencies:
    "インストール時に Python の依存関係を準備します。モデルと初期設定はモジュールの説明を確認してください。",
  moduleDependencyConflict:
    "モジュールの依存関係がバックエンド環境と競合しています",
  moduleDependencyVersion:
    "{name} {installed} は導入済みです。モジュールには {required} が必要です。",
  moduleDependencyImportConflict:
    "{name} は既存の同名 Python モジュールと競合しています。",
  moduleDependencyInstallFailed:
    "Python の依存関係をインストールできませんでした",
  moduleDependencyResolutionFailed: "要件を満たす互換 wheel が見つかりません",
  moduleDependencyVenvRequired:
    "自動インストールにはバックエンドの Python 仮想環境が必要です",
  moduleRequirementsInvalid: "モジュールの Python 依存関係の宣言が無効です",
  moduleWheelhouseInvalid: "モジュールパッケージ内の wheel が無効です",
  modulePythonIncompatible:
    "このモジュールに対応していない Python バージョンです",
  modulePythonVersion:
    "現在の Python は {version} です。モジュールには {required} が必要です。",
  modulePythonBundleInvalid: "モジュール付属の Python 環境を使用できません",
  moduleBundledPythonMissingDependencies:
    "付属の Python {version} に {dependencies} がありません。完全なパッケージを使用してください。",
  moduleMissingPythonDependencies:
    "Python {version} に {dependencies} が必要です。リポジトリの手順に従って導入し、バックエンドを再起動してください。",
  actions: "アクション",
  quickParameters: "ノードのパラメータ",
  closeQuickParameters: "ノードパラメータの小ウィンドウを閉じる",
  chooseNode: "ノードを選択",
  updateHot: "実行中のパラメータを更新",
  hotPending: "次の処理またはリクエストの前にパラメータを更新します",
  liveParametersUnknown:
    "モジュールの状態を確認中です。しばらくお待ちください。",
  liveParametersInactive:
    "動作中のモジュールがありません。下書きを保存し、グラフを適用してデバイスを開始してから即時更新してください。",
  liveParametersNotApplied:
    "このノードは実行中のグラフに含まれていません。先にグラフを適用してください。",
  liveParametersSwitching:
    "グラフを切り替え中です。適用完了後に即時更新してください。",
  parameterRevision: "パラメータリビジョン",
  reprepareHint:
    "保存でパラメータとリンクを記録します。実行中の即時反映項目には保存と即時更新を使用してください。他の項目はデバイスを停止してグラフを適用してください。",
  deleteNode: "ノードを削除",
  clickPorts:
    "ポートをクリックし、互換性のあるポートで接続します。Esc でキャンセル。",
  wiring: "接続中",
  cancelWiring: "接続をキャンセル",
  deleteHint: "ノードや線を選択して Delete で削除。Ctrl+Z で元に戻します。",
  graphCounts: "{nodes} ノード · {edges} 接続",
  draft: "下書き",
  saveDraft: "下書きを保存",
  exportJson: "JSON を出力",
  importJson: "JSON を読み込む",
  warm: "ウォーム切替 · 旧グラフを維持",
  cold: "コールド切替 · 先に安全ミュート",
  policy: "グラフ切替方式",
  undo: "元に戻す",
  redo: "やり直す",
  compileReport: "コンパイルと形式交渉",
  moduleDefaults: "モジュールの既定値",
  instance: "ノードインスタンス",
  saveDefaults: "既定値を保存",
  defaultsHint:
    "既定値はこのプロファイルの新規ノードに適用されます。既存ノードは個別に設定できます。",
  fullParameters: "すべてのパラメータ",
  detailedActions: "モジュールアクション",
  profileArtifacts: "プロファイルの成果物",
  noArtifacts: "このプロファイルには、このモジュールの成果物がまだありません",
  select: "選択…",
  hot: "即時反映",
  reprepare: "グラフ適用",
  submitting: "送信中…",
  enrollmentAudio: "登録用音声 · WAV / FLAC",
  enroll: "声を登録",
  bake: "音声分離モデルを生成",
  validateArtifact: "現在のアーカイブを検証",
  installModule: "ローカルのモジュールパッケージをインストール",
  trustedHint:
    "モジュールコードはローカル権限で動作します。信頼できる ZIP のみインストールしてください。",
  trust: "このモジュールのコードを信頼する",
  moduleArchive: "モジュール ZIP パッケージ",
  activate: "有効にする",
  uninstall: "アンインストール",
  current: "有効",
  importAsset: "公開モデルを読み込む",
  publicModel: "公開 ONNX モデル",
  assetHint:
    "SHA-256、配布元、ライセンスが必要です。個人用モデルはプロファイルに保存されます。",
  chooseAudio: "音声を選択し、現在の下書きで処理",
  fileHint: "形式の交渉、リサンプリング、末尾の排出を自動で実行します。",
  chooseFile: "WAV / FLAC ファイルを選択",
  audioFile: "オフライン音声ファイル",
  originalKept: "元のファイルはコンピューターに保持されます",
  outputFormat: "出力形式",
  runOffline: "オフライン処理を実行",
  jobs: "タスク",
  jobsHint: "バックグラウンド処理 · 確定前のタスクはキャンセルできます",
  noJobs: "タスクはありません。グラフや音声ファイルを送信してください。",
  cancel: "キャンセル",
  downloadAudio: "音声",
  downloadReport: "レポート",
  undoLimit: "元に戻せる最大回数",
  undoHint:
    "履歴はグラフの下書きにのみ適用されます。入力欄の Ctrl+Z は通常のテキスト編集として機能します。",
  runtimeDiagnostics: "実行時診断とログ",
  openHealth: "診断ページを開く",
  logRetention: "保持する起動ログ数",
  logRetentionHint:
    "現在の起動ログを含みます。保持数を減らして保存すると、上限を超えた古いログはすぐに削除されます。",
  supportText:
    "ホームでデバイスの選択と状態確認、モジュール設定でパラメータ表と声の登録・モデル生成を行います。グラフの選択・検証・保存と適用はキャンバス上部から操作できます。",
  licenses: "第三者のライセンス",
  localEndpoint: "ローカルサービス",
  audioSafety:
    "実行中の障害時は安全ミュートになります。グラフを再適用する前に、エラーと設定を確認してください。",
  connectionLost:
    "状態の接続が切れました。自動再接続中です。バックエンドの音声処理には影響しません。",
  jobQueued: "待機中",
  jobRunning: "実行中",
  jobCompleted: "完了",
  jobFailed: "失敗",
  jobCancelled: "キャンセル済み",
  graphJob: "グラフトランザクション",
  offlineJob: "オフライン処理",
  deviceStart: "デバイス開始",
  deviceStop: "デバイス停止",
  installJob: "モジュールのインストール",
  assetJob: "モデルの読み込み",
  errorNode: "ノードが存在しません",
  errorPort: "ポートが存在しません",
  errorType: "ポートの種類が一致しません",
  errorProducer:
    "入力は一つの出力にのみ接続できます。複数入力には Merge を使用してください。",
  errorCycle: "この接続は循環を作ります",
  staleWorkspace:
    "現在の処理グラフが変わりました。編集前にグラフを再読み込みしてください。",
  conflict: "構成リビジョンが競合しています。構成を再読み込みしてください。",
  stopBeforeSwitch: "処理グラフを切り替える前にデバイスを停止してください",
  busySwitch: "現在のタスクまたはグラフの切替が終わるまでお待ちください",
  reload: "処理グラフを再読み込み",
  reloadGraphConfirm:
    "処理グラフ、デバイス経路、またはパラメータ表に未保存の変更があります。変更を破棄して再読み込みしますか？",
  endpointHint: "入出力デバイスはホームの経路設定で管理します",
  ttsCredentialsRejected:
    "クラウド音声の認証に失敗しました。キーとリージョンを確認してください。",
  ttsRateLimited:
    "クラウド音声の要求が制限されました。クォータを確認して手動で再試行してください。",
  ttsServiceUnavailable:
    "クラウド音声の接続失敗またはタイムアウトです。ネットワークとサービスを確認してください。",
  ttsAudioInvalid: "クラウド音声から有効な音声が返されませんでした。",
  ttsTextLimit: "合成テキストが空か、長さの上限を超えています。",
  ttsQwenModel: "百錬音声モデル",
  ttsQwenVoice: "百錬の音色",
  ttsQwenWorkspace: "百錬ワークスペース ID（任意）",
  ttsQwenModelHint:
    "Qwen-Audio-TTS は自動的に WebSocket を使用し、Qwen3-TTS-Flash などは HTTP を使用します。",
  ttsQwenVoiceHint:
    "モデルに対応するシステム音色または複製音色を指定します。空欄は既定音色。異なるモデルの音色は併用できません。",
  ttsQwenWorkspaceHint:
    "専用ドメインを使用する場合に指定します。空欄は地域の標準ドメインを使用します。",
  ttsQwenWorkspaceInvalid:
    "百錬ワークスペース ID が無効です。小文字・数字・ハイフンを使用するか、空欄にしてください。",
  ttsAudioLimit:
    "合成音声が時間または転送量の上限を超えました。テキストを短くするか最大音声時間を確認してください。",
  ttsRequestRejected:
    "音声サービスがリクエストを拒否しました。モデル・音色・リージョン・API の組み合わせを確認してください。",
  cloudRequestSkipped:
    "今回のリクエストは失敗し、出力をスキップしました。処理グラフは継続し、次のメッセージを送信できます",
  cloudRequestFailed:
    "クラウドへのリクエストに失敗しました。サービス設定や接続を確認してください",
  cloudFailedRequests: "失敗したリクエスト {count} 件",
  savingDeviceBindings: "デバイス選択を保存中…",
  deviceBindingsSaved: "デバイス選択を現在のグラフに保存しました。",
  deviceBindingsAutoSave:
    "デバイス選択はこのグラフに自動保存され、再起動や一覧の順序変更後も同じデバイスを使用します。",
  deviceRoutesBusy:
    "デバイスを停止し、グラフ／デバイスの処理完了後に選択を変更してください",
  deviceBindingsChanged:
    "デバイス選択または現在のグラフが別の操作で変更されました。更新して再選択してください",
  workbenchTitle: "リアルタイム音声ワークベンチ",
  parameterTargetLufs: "目標ラウドネス",
  parameterOutputGain: "出力ゲイン",
  parameterInferenceSilence: "推論の無音しきい値",
  parameterAzureVoice: "Azure の音声",
  workbenchStartFirst: "エンドポイントセッションを開始すると開けます",
  workbenchAudio: "音声処理",
  workbenchSpeech: "音声認識とテキスト",
  workbenchParameters: "リアルタイム設定",
  workbenchAllFields: "全 {count} 項目",
  workbenchCurrentParameters: "現在の実行設定",
  workbenchPresetNeedsApply: "再適用が必要",
  workbenchUnsaved: "保存済みの設定と異なります",
  workbenchEmpty:
    "このセッションにリアルタイム調整に対応するモジュールはありません。",
  workbenchNoVisible: "現在の設定で調整できる項目はありません。",
  workbenchExactValue: "{label}の数値入力",
  workbenchGraphTarget: "現在のグラフに保存",
  workbenchTemporaryOnly: "セッション内の調整のみ",
  workbenchNoSaveTarget:
    "保存済みのノード、バージョン、またはプリセットが実行中のグラフと異なります。リアルタイム調整は可能です。",
  workbenchCounts: "切替待ち {apply} ノード · 保存待ち {save} ノード",
  workbenchPending: "次の入力を受け取ると反映します。",
  workbenchApplied: "現在のセッションに反映しました。",
  workbenchSaved: "保存しました。処理グラフを再適用すると読み込まれます。",
  workbenchApply: "リアルタイム設定を切り替える",
  workbenchSave: "現在の設定を保存",
  workbenchConfirmPreset:
    "{names} の変更項目を上書きしますか？ これらのプリセットを参照するグラフは、次回の適用時に変更を読み込みます。",
  workbenchSharedConflict:
    "同じプリセットの項目に複数のノードから異なる値が設定されています。値を合わせてから保存してください。",
  workbenchRevisionConflict:
    "実行中の値が変更されたか、反映待ちです。現在の値を読み込んで再試行してください。",
  workbenchSessionChanged:
    "エンドポイントセッションが終了または切り替わりました。",
  workbenchInvalidValues: "表示された項目の値と範囲を確認してください。",
  workbenchInvalidJson: "項目の型に合った JSON を入力してください。",
  workbenchReload: "実行中の値を読み込む",
};
export default ja;
