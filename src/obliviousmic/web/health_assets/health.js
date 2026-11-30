const languages = ["zh-CN", "en", "ja"];
const labels = {
  title: ["运行诊断", "Diagnostics", "診断"],
  current: ["当前状态", "Current status", "現在の状態"],
  history: ["历史日志", "Log history", "ログ履歴"],
  refresh: ["刷新", "Refresh", "更新"],
  copy: ["复制诊断摘要", "Copy diagnostics", "診断要約をコピー"],
  copied: ["已复制诊断摘要", "Diagnostics copied", "診断要約をコピーしました"],
  copyError: [
    "无法复制诊断摘要",
    "Could not copy diagnostics",
    "診断要約をコピーできませんでした",
  ],
  loading: ["正在读取诊断信息", "Loading diagnostics", "診断情報を読み込み中"],
  loadError: [
    "无法读取诊断信息",
    "Could not load diagnostics",
    "診断情報を読み込めませんでした",
  ],
  authRequired: [
    "请输入启动终端中的访问令牌",
    "Enter the access token from the terminal",
    "端末に表示されたアクセストークンを入力してください",
  ],
  token: ["访问令牌", "Access token", "アクセストークン"],
  signIn: ["连接", "Connect", "接続"],
  failure: ["最近一次故障", "Latest failure", "最新の障害"],
  connection: ["服务连接", "Connection", "接続状態"],
  graph: ["当前处理图", "Current graph", "現在のグラフ"],
  endpoints: ["设备与缓冲", "Devices and buffers", "デバイスとバッファー"],
  modules: ["图中模块", "Graph modules", "グラフのモジュール"],
  storage: ["数据与日志", "Data and logs", "データとログ"],
  logFile: ["启动日志", "Session log", "起動ログ"],
  fullLog: ["打开完整日志", "Open full log", "ログ全体を開く"],
  emptyHistory: [
    "暂无启动日志",
    "No session logs yet",
    "起動ログはまだありません",
  ],
  missingLog: [
    "该日志已不存在，请刷新列表",
    "This log is unavailable. Refresh the list.",
    "ログが見つかりません。一覧を更新してください。",
  ],
  tailOnly: [
    "这里显示日志末尾，请打开完整日志查看前面的记录。",
    "Showing the end of this log. Open the full log for earlier events.",
    "ログの末尾を表示しています。以前の記録はログ全体を開いて確認できます。",
  ],
  activeLog: ["（本次启动）", " (current)", "（現在）"],
  connected: ["已连接", "Connected", "接続済み"],
  wsFailed: ["未收到状态", "No status received", "状態を受信できませんでした"],
  checking: ["检查中", "Checking", "確認中"],
  unknown: ["未知", "Unknown", "不明"],
  webui: ["主界面", "Main WebUI", "メイン WebUI"],
  built: ["已构建", "Built", "ビルド済み"],
  notBuilt: [
    "缺少构建文件",
    "Build files missing",
    "ビルドファイルが見つかりません",
  ],
  version: ["本体版本", "Version", "バージョン"],
  name: ["名称", "Name", "名前"],
  appliedState: ["应用状态", "Apply state", "適用状態"],
  runtime: ["图运行状态", "Runtime state", "実行状態"],
  audioSession: ["音频会话", "Audio session", "オーディオセッション"],
  revision: ["已应用修订号", "Applied revision", "適用済みリビジョン"],
  applied: ["已应用", "Applied", "適用済み"],
  not_applied: ["未应用", "Not applied", "未適用"],
  saved_not_applied: [
    "已保存，未应用",
    "Saved, not applied",
    "保存済み、未適用",
  ],
  applying: ["应用中", "Applying", "適用中"],
  busy: [
    "控制面忙，请稍后刷新",
    "Backend busy. Refresh shortly.",
    "処理中です。しばらくしてから更新してください。",
  ],
  unavailable: ["暂不可用", "Unavailable", "利用不可"],
  running: ["运行中", "Running", "実行中"],
  stopped: ["已停止", "Stopped", "停止済み"],
  starting: ["启动中", "Starting", "起動中"],
  stopping: ["停止中", "Stopping", "停止中"],
  ready: ["就绪", "Ready", "準備完了"],
  idle: ["空闲", "Idle", "待機中"],
  safe: ["安全状态", "Safe fallback", "安全状態"],
  error: ["故障", "Error", "エラー"],
  failed: ["故障", "Failed", "エラー"],
  input: ["输入", "Input", "入力"],
  output: ["输出", "Output", "出力"],
  endpoint: ["端点", "Endpoint", "エンドポイント"],
  rate: ["采样率", "Sample rate", "サンプルレート"],
  queuedFrames: ["队列（帧）", "Queue (frames)", "キュー（フレーム）"],
  peakBlocks: ["峰值（块）", "Peak (blocks)", "ピーク（ブロック）"],
  overruns: ["溢出", "Overruns", "オーバーラン"],
  underruns: ["欠载", "Underruns", "アンダーラン"],
  mergeWarnings: ["混音告警", "Mixer warnings", "ミキサーの警告"],
  mergeAudioMs: [
    "补静音或丢弃（ms）",
    "Silence or dropped audio (ms)",
    "無音補完・破棄（ms）",
  ],
  mergeDropped: [
    "队列已满，生成音频未播放",
    "Queue full, generated audio dropped",
    "待ち行列がいっぱいのため生成音声を破棄",
  ],
  mergeWaiting: ["正在补静音", "Inserting silence", "無音で補完中"],
  mergeRecovered: ["已恢复", "Recovered", "復旧済み"],
  mergeEnded: ["输入已结束", "Input ended", "入力終了"],
  node: ["节点", "Node", "ノード"],
  module: ["模块版本", "Module version", "モジュールのバージョン"],
  requests: [
    "请求成功 / 失败",
    "Requests OK / Failed",
    "リクエスト 成功 / 失敗",
  ],
  latestError: ["最近请求错误", "Last request error", "最新のリクエストエラー"],
  noEndpoints: [
    "暂无设备会话数据",
    "No device session data",
    "デバイスセッション情報がありません",
  ],
  noModules: [
    "暂无已应用的处理模块",
    "No applied processing modules",
    "適用済みモジュールがありません",
  ],
  time: ["时间", "Time", "時間"],
  reason: ["错误码", "Error code", "エラーコード"],
  phase: ["阶段", "Phase", "段階"],
  dataPath: ["数据目录", "Data directory", "データフォルダー"],
  tempPath: ["临时目录", "Temporary directory", "一時フォルダー"],
  logPath: ["日志目录", "Log directory", "ログフォルダー"],
  logStatus: ["日志写入", "Logging", "ログの書き込み"],
  diskSpace: ["磁盘剩余空间", "Free disk space", "ディスクの空き容量"],
  recording: ["写入中", "Recording", "記録中"],
  notRecording: ["当前未写入", "Not recording", "記録なし"],
  logRetention: ["保留份数", "Logs kept", "保持するログ数"],
};

const byId = (id) => document.getElementById(id);
const historyView = new URLSearchParams(location.search).get("view") === "logs";
let language = "zh-CN";
let snapshot;
let socketStatus;
let logRead = 0;

function t(key) {
  return labels[key]?.[languages.indexOf(language)] ?? key;
}

function useLanguage(value) {
  if (languages.includes(value)) language = value;
  document.documentElement.lang = language;
  document.title = "ObliviousMic · " + t("title");
  for (const element of document.querySelectorAll("[data-label]")) {
    if (element.id !== "message")
      element.textContent = t(element.dataset.label);
  }
}

function item(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function details(id, entries) {
  byId(id).replaceChildren(
    ...entries.flatMap(([key, value]) => [
      item("dt", key),
      item("dd", value ?? "—"),
    ]),
  );
}

function table(id, headings, rows, empty) {
  const target = byId(id);
  if (!rows.length) {
    target.replaceChildren(item("p", t(empty)));
    return;
  }
  const result = document.createElement("table");
  const top = result.createTHead().insertRow();
  for (const label of headings) {
    const cell = item("th", t(label));
    cell.scope = "col";
    top.append(cell);
  }
  const body = result.createTBody();
  for (const values of rows) {
    body.insertRow().append(...values.map((value) => item("td", value ?? "—")));
  }
  const wrapper = document.createElement("div");
  wrapper.className = "table-wrap";
  wrapper.append(result);
  target.replaceChildren(wrapper);
}

function renderStatus(data) {
  const {
    graph,
    endpoints = [],
    merge_warnings = [],
    modules = [],
    startup_errors = [],
    failure,
    logs,
  } = data;
  details("connection", [
    ["HTTP", t("connected")],
    ["WebSocket", t(socketStatus)],
    [t("webui"), t(data.webui_built ? "built" : "notBuilt")],
    [t("version"), data.version],
    ["Python", data.python],
  ]);
  details("graph", [
    [t("name"), graph.name],
    [t("appliedState"), t(graph.state)],
    [t("runtime"), t(graph.runtime)],
    [t("audioSession"), t(graph.session)],
    [t("revision"), graph.revision],
  ]);
  byId("failure-panel").hidden = !failure;
  if (failure) {
    details("failure", [
      [t("time"), failure.at],
      [t("reason"), failure.reason ?? failure.event],
      [t("phase"), failure.phase],
      [t("node"), failure.node_id ?? failure.endpoint],
      [
        t("module"),
        [failure.module_id, failure.module_version].filter(Boolean).join(" ") ||
          null,
      ],
    ]);
  }
  table(
    "endpoints",
    ["endpoint", "rate", "queuedFrames", "peakBlocks", "overruns", "underruns"],
    endpoints.map((row) => [
      row.id + " · " + t(row.direction),
      row.sample_rate + " Hz",
      row.capacity_frames
        ? row.queued_frames + " / " + row.capacity_frames
        : row.queued_frames,
      row.peak_queued_blocks,
      row.overruns,
      row.underruns,
    ]),
    "noEndpoints",
  );
  table(
    "merge-warnings",
    ["time", "endpoint", "phase", "mergeAudioMs"],
    merge_warnings.slice().reverse().map((row) => [
      row.at,
      row.node_id + "." + row.port,
      t(
        row.code === "merge_overlay_queue_full"
          ? "mergeDropped"
          : row.outcome === "recovered"
            ? "mergeRecovered"
            : row.outcome === "ended"
              ? "mergeEnded"
              : "mergeWaiting",
      ),
      row.dropped_ms ?? row.silence_ms,
    ]),
    "mergeWarnings",
  );
  byId("merge-warnings-panel").hidden = !merge_warnings.length;
  table(
    "modules",
    ["node", "module", "requests", "latestError"],
    modules.map((row) => [
      row.id,
      row.version ? row.module + " v" + row.version : row.module,
      row.request.successes === undefined
        ? null
        : (row.request.successes ?? 0) + " / " + (row.request.failures ?? 0),
      row.request.error_code,
    ]),
    "noModules",
  );
  const errors = byId("startup-errors");
  errors.replaceChildren(
    ...startup_errors.map((error) =>
      item("li", (error.module_id ?? error.kind) + " · " + error.error),
    ),
  );
  errors.hidden = !startup_errors.length;
  const free =
    data.free_bytes == null
      ? null
      : new Intl.NumberFormat(language, { maximumFractionDigits: 2 }).format(
          data.free_bytes / 2 ** 30,
        ) + " GiB";
  details("storage", [
    [t("dataPath"), data.data_directory],
    [t("tempPath"), data.temporary_directory],
    [t("diskSpace"), free],
    [t("logPath"), logs.directory],
    [t("logFile"), logs.current],
    [t("logStatus"), t(logs.recording ? "recording" : "notRecording")],
    [t("logRetention"), logs.retention],
  ]);
  byId("copy").hidden = false;
  byId("status").hidden = false;
}

function message(key = "", error = false) {
  const element = byId("message");
  element.textContent = t(key);
  element.toggleAttribute("data-error", error);
  element.hidden = !key;
}

async function get(path) {
  const response = await fetch(path, {
    credentials: "same-origin",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw response;
  return response.json();
}

function probeEvents() {
  return new Promise((resolve) => {
    const url = new URL("/ws/v1/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(url);
    const finish = (result) => {
      clearTimeout(timer);
      socket.onmessage = socket.onclose = socket.onerror = null;
      socket.close();
      resolve(result);
    };
    const timer = setTimeout(() => finish("wsFailed"), 3000);
    socket.onclose = socket.onerror = () => finish("wsFailed");
    socket.onmessage = (event) => {
      try {
        if (JSON.parse(event.data).type === "metrics") finish("connected");
      } catch {
        finish("wsFailed");
      }
    };
  }).catch(() => "wsFailed");
}

async function showLog() {
  const name = byId("log-select").value;
  const revision = ++logRead;
  const content = byId("log-content");
  const note = byId("log-note");
  const link = byId("full-log");
  link.hidden = content.hidden = true;
  note.textContent = t("loading");
  const url = "/api/v1/health/logs/" + encodeURIComponent(name);
  try {
    const log = await get(url);
    if (revision !== logRead) return;
    content.textContent = log.text;
    content.hidden = false;
    link.href = url + "?full=true";
    link.hidden = false;
    note.textContent = log.truncated ? t("tailOnly") : "";
  } catch (error) {
    if (revision === logRead)
      note.textContent = t(error.status === 404 ? "missingLog" : "loadError");
  }
}

async function showHistory() {
  const history = await get("/api/v1/health/logs");
  useLanguage(history.language);
  const select = byId("log-select");
  const preferred = select.value || history.current;
  select.replaceChildren(
    ...history.files.map((name) => {
      const option = item(
        "option",
        name + (name === history.current ? t("activeLog") : ""),
      );
      option.value = name;
      return option;
    }),
  );
  byId("history").hidden = false;
  byId("log-tools").hidden = !history.files.length;
  if (!history.files.length) {
    logRead++;
    byId("log-content").hidden = true;
    byId("log-note").textContent = t("emptyHistory");
    return;
  }
  if (history.files.includes(preferred)) select.value = preferred;
  await showLog();
}

async function refresh() {
  const button = byId("refresh");
  button.disabled = true;
  message("loading");
  try {
    if (historyView) {
      await showHistory();
    } else {
      snapshot = await get("/api/v1/health");
      useLanguage(snapshot.language);
      socketStatus = "checking";
      renderStatus(snapshot);
      message();
      socketStatus = await probeEvents();
      renderStatus(snapshot);
    }
    byId("auth").hidden = true;
    message();
  } catch (error) {
    byId(historyView ? "history" : "status").hidden = true;
    byId("copy").hidden = true;
    if (error.status === 401) {
      byId("auth").hidden = false;
      message("authRequired", true);
    } else {
      message("loadError", true);
    }
  } finally {
    button.disabled = false;
  }
}

async function authenticate(value) {
  const response = await fetch("/api/session", {
    method: "POST",
    credentials: "same-origin",
    headers: { Authorization: "Bearer " + value },
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw response;
  byId("token").value = "";
}

byId(historyView ? "logs-tab" : "status-tab").setAttribute(
  "aria-current",
  "page",
);
byId("refresh").addEventListener("click", refresh);
byId("log-select").addEventListener("change", showLog);
byId("auth").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await authenticate(byId("token").value);
    await refresh();
  } catch {
    message("authRequired", true);
  }
});
byId("copy").addEventListener("click", async () => {
  const {
    data_directory,
    temporary_directory,
    logs,
    language,
    graph,
    ...report
  } = snapshot;
  const { name, ...graphStatus } = graph;
  try {
    await navigator.clipboard.writeText(
      JSON.stringify(
        { ...report, graph: graphStatus, websocket: socketStatus },
        null,
        2,
      ),
    );
    message("copied");
  } catch {
    message("copyError", true);
  }
});

async function start() {
  try {
    useLanguage(localStorage.getItem("obmic.language"));
  } catch {
    useLanguage(language);
  }
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (token) {
    history.replaceState(null, "", location.pathname + location.search);
    try {
      await authenticate(token);
    } catch {
      byId("auth").hidden = false;
    }
  }
  await refresh();
}

start();
