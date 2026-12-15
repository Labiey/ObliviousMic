<p align="center">
  <a href="README.en_us.md">English</a> · 简体中文
</p>

<p align="center">
  <img src="frontend/public/favicon.svg" width="72" height="72" alt="ObliviousMic 标志">
</p>

<h1 align="center">ObliviousMic</h1>

<p align="center"><strong>Windows 本地音频工作台</strong></p>

<p align="center">
  在一张处理图上连接麦克风、应用音频、语音处理模块和输出设备。
</p>

<p align="center">
  <a href="https://github.com/Labiey/ObliviousMic/releases"><strong>下载发布版</strong></a> ·
  <a href="#安装并启动">快速开始</a> ·
  <a href="#模块与额外依赖">浏览模块</a> ·
  <a href="#运行诊断">运行诊断</a> ·
  <a href="#开发与验证">开发</a>
</p>

<p align="center">
  <code>Windows 10 / 11 x64</code> · <code>Python 3.11–3.15</code> · <a href="LICENSE">Apache-2.0</a>
</p>

<p align="center">
  <a href="docs/media/webui-overview.png">
    <img src="docs/media/webui-overview.png" width="960" alt="ObliviousMic 的处理图、模块库和主页错层展示">
  </a>
  <br>
  <sub>WebUI 预览 · 处理图、模块库和主页</sub>
</p>

## 功能一览

| 功能 | 可以做什么 |
| --- | --- |
| **可视化音频路由** | 在画布上串联、分流或合并麦克风、应用音频、文件与文本流。查看音频端口的采样率，选中重采样连线可查看转换详情。 |
| **实时音频工作台** | 会话运行时集中调节模块支持的实时参数。用滑条、旋钮或数值框操作，选择临时切换或持久保存。 |
| **语音处理与文本流** | 组合降噪、声纹门控、识别、翻译、字幕和语音合成。按处理图的需要选择本地模型或配置在线服务。 |
| **独立模块、主题与诊断** | 从模块库安装扩展，切换中文、英文或日文界面及 ZIP 主题。通过任务记录和运行诊断查看安装进度、故障节点及历史日志。 |

### 常用处理图

| 常用场景 | 处理图示例 |
| --- | --- |
| 游戏与会议语音 | 麦克风 → 降噪 → 音量均衡 → 音频设备输出 |
| 直播混音 | 麦克风与应用音频 → 音频合并 → 音频设备输出／音频文件输出 |
| 双语字幕 | 麦克风 → 语音识别 → 文本翻译 → 悬浮字幕 |
| 文字转语音 | 文本输入 → 在线语音合成 → 音频设备输出 |

## 安装并启动

推荐使用 **Windows 10／11 x64 + Python 3.12 x64**。框架支持 CPython 3.11–3.15。使用本地 AI 模型时请选 3.11–3.14，应用音频输入需要 Windows build 20348 或更高。

### 使用发布版 wheel

从发布页下载 `.whl` 并在其所在目录打开 PowerShell。把示例中的文件名换成下载的文件名。wheel 已包含构建好的 WebUI，可直接安装 Python 依赖。[下载发布版](https://github.com/Labiey/ObliviousMic/releases)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install ".\obliviousmic-0.3.3-py3-none-any.whl[web,devices,loudness,models,speech,translation]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m obliviousmic serve
```

### 从源码安装

准备 Node.js **22.12+**。在解压后包含 `pyproject.toml` 的可写目录打开 PowerShell，安装依赖并构建 WebUI。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[web,devices,loudness,models,speech,translation]"
.\.venv\Scripts\python.exe -m pip check

Push-Location frontend
npm ci
npm run build
Pop-Location

.\.venv\Scripts\python.exe -m obliviousmic serve
```

WebUI 默认监听本机。启动后打开终端显示的地址，默认是 [127.0.0.1:8765](http://127.0.0.1:8765/)。保持终端运行，按 `Ctrl+C` 退出。以后启动时直接运行最后一条命令。

上述依赖覆盖内置处理、设备访问和常用模型运行环境。可选模块请在 WebUI 的模块库中安装。常规初装需联网获取 Python 依赖。

<details>
<summary>Python 3.15、可选依赖与启动参数</summary>

- 使用 Python 3.15 时，将命令改为 `py -3.15 -m venv .venv`，安装组合使用 `[web,devices,loudness,translation]`。本地推理模块使用上面的 Python 3.12 安装方式。
- 源码环境可用 `pip install -e ".[speech,translation]"` 补齐 Whisper 和翻译的参考依赖，或用 `pip install -e ".[openvino]"` 安装可选推理后端。wheel 用户为同一文件路径追加对应 extras。
- 悬浮字幕依赖 Python/Tk。可用虚拟环境的 Python 执行 `-m tkinter` 检查。
- `serve --data-dir <路径>` 指定数据目录。`serve --port 8766` 更改 WebUI 端口。`serve --token` 启用访问令牌，也可用 `serve --token YOUR_TOKEN` 指定值。
- 完整参数可通过 `.\.venv\Scripts\python.exe -m obliviousmic serve --help` 查看。请为同时运行的实例使用各自的数据目录。

</details>

## 第一次使用

1. 在 Windows 隐私设置中允许 Python 访问麦克风。
2. 打开「处理图」。默认线路为 **麦克风输入 → 音频设备输出**，可以从右侧添加模块并连接端口。
3. 点击「验证并应用」准备模块并切换到新线路。要继续编辑时，可以先用「保存当前配置」保存草稿。
4. 在主页的「已应用图的输入与输出」选择本机设备，再点「启动端点会话」。首次试听可使用耳机，并在主页观察电平和运行指标。

运行后可打开「实时音频工作台」调节支持热更新的参数。「立即切换参数配置」将修改应用到当前会话，「保存当前设置」会把设置写入处理图或关联参数表。

需要把声音送进游戏或通话软件时，可使用 [VB-CABLE](https://vb-audio.com/Cable/)。在 ObliviousMic 里选择 **CABLE Input** 作为输出，再在目标软件里将麦克风选为 **CABLE Output**。[音频设备指南](docs/guides/AUDIO_DEVICES_ZH_CN.md) · [应用音频输入](docs/guides/APPLICATION_AUDIO_ZH_CN.md)

## 模块与额外依赖

**内置**音频延迟、音频门控、音频合并、音量调节和音量均衡。一个音频输出端可以连接多个输入端，多路信号需要混合时接入「音频合并」。

从「模块库 → 安装新模块」搜索并安装扩展，也可导入官方发布的 `.obmic.zip`。下载和安装可在后台进行，处理图仍可继续编辑。安装时会校验包声明和 SHA-256。[官方模块仓库](https://github.com/Labiey/ObliviousMic-Modules) · [模块安装包](https://github.com/Labiey/ObliviousMic-Modules/releases)

| 模块 | 首次使用 |
| --- | --- |
| 通用语音降噪 · DPDFNet | 包含轻量和增强模型，安装后选择需要的模式。 |
| 声纹识别 · CAM++ | 包含公共声纹模型，登记一次声音即可在图中控制门控。 |
| 目标说话人分离 · BSRNN | 导入有权使用的兼容 ONNX 模板，再登记声音并初始化模型。模板需自行准备。 |
| 语音识别 · Whisper | 使用 `speech` 依赖和模块包内的 Whisper Small 资源。 |
| 在线语音识别 | 配置 OpenAI 兼容服务、Azure Speech 或阿里云百炼。 |
| 文本翻译 | 可使用默认免密钥引擎，也可配置其他已支持的翻译服务。 |
| 在线语音合成 | 配置阿里云百炼、Azure Speech 或 DeepSeek。 |
| 悬浮字幕 | 确认 Python/Tk 可用，将文本流连接到字幕模块。 |

模块版本由 WebUI 的官方目录显示。模块声明了 `requirements.txt` 时，安装器可以补齐 Python wheel。包内带齐适用 wheel 时可离线安装依赖。安装任务会报告共享依赖的版本冲突。旧式模块包仍按作者说明补装依赖，重启后端后再安装。[模块发现与安装](docs/guides/PACKAGE_DISCOVERY_ZH_CN.md) · [模块分发规范](docs/spec/MODULE_DISTRIBUTION_V1.md)

## 图、参数与模型如何保存

处理图保存节点、连线及参数表引用。多个节点引用同一份参数表时会共享设置，使用不同设置可新建一份表。声纹登记、模型档案选择和完整性校验在相应模块内管理。[参数表与模型档案](docs/spec/VOICE_IDENTITIES_AND_PRESETS.md)

安装新版模块后，对处理图中的旧节点使用「更新此节点」，检查端口及参数后再验证并应用。[模块升级与恢复](docs/guides/UPGRADE_ZH_CN.md)

<details>
<summary>数据目录结构</summary>

默认数据根目录为启动目录下的 `.\data`，也可用 `--data-dir` 指定。

| 路径 | 内容 |
| --- | --- |
| `graphs/index.json`、`state/active_graph.json` | 命名处理图清单与当前选择 |
| `graphs/<图 ID>/preview.json`、`graphs/<图 ID>/state/main.json` | 保存的草稿和已应用的配置 |
| `graphs/<图 ID>/state/endpoint_device_routes.json` | 各输入和输出的设备绑定 |
| `modules/<模块 ID>/presets/` | 模块参数表 |
| `modules/<模块 ID>/resources/`、`profiles/`、`assets/` | 受管理的模型、档案与资产 |
| `plugins-data/`、`themes-data/` | 安装的模块与主题 |
| `logs/`、`tmp/` | 每次启动的诊断日志与临时文件 |

</details>

## 运行诊断

从「设置与支持 → 运行诊断与日志」进入，或打开 [本地 /health](http://127.0.0.1:8765/health)。这里能查看运行状态、出错节点、错误码和历史日志。日志默认写入 `.\data\logs` 并保留 20 份，可在设置中调整。

| 遇到的问题 | 从哪里排查 |
| --- | --- |
| 页面显示 `webui_not_built` | 在 `frontend` 下运行 `npm ci` 和 `npm run build`，或安装含 WebUI 的发布版 wheel。 |
| 图已应用，端点启动失败 | 在主页检查设备选择和麦克风权限，再查看任务记录。设备插拔后可刷新列表。 |
| 端口占用 | 在启动命令的 `serve` 后加 `--port 8766`，再打开终端显示的新地址。 |
| 运行中断或声音卡顿 | 在 `/health` 查看故障节点，并在主页检查节点耗时、丢帧和欠载。 |
| 模块安装失败 | 查看任务记录中的缺失依赖、版本冲突或下载错误，再按模块仓库说明处理。 |

[设备插拔与稳定绑定](docs/guides/DEVICE_BINDINGS_ZH_CN.md) · [主题制作](docs/guides/WEBUI_THEMES_ZH_CN.md)

## 开发与验证

当前正式版本为 **0.3.3**。[验证工作流](.github/workflows/verify.yml)覆盖框架测试、WebUI 构建和发行包检查。

| 开发方向 | 入口 |
| --- | --- |
| 模块与第三方运行时 | [Module API](docs/spec/MODULE_API_V1.md) · [跨语言 SDK](docs/spec/FOREIGN_RUNTIME_V1.md) |
| 处理图与文本流 | [处理图 Schema](docs/spec/GRAPH_SCHEMA_V1.md) · [文本流](docs/spec/TEXT_STREAM_V1.md) |
| WebUI 与主题 | [Web 控制 API](docs/spec/WEB_CONTROL_V1.md) · [主题包](docs/spec/WEBUI_THEMES_V1.md) |

<details>
<summary>测试、打包与恢复验证</summary>

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,web,devices,loudness,models]" ziglang
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests tools examples/modules
.\.venv\Scripts\python.exe -m ruff format --check src tests tools examples/modules

Push-Location frontend
npm test
npm run build
Pop-Location

.\.venv\Scripts\python.exe -m pip wheel . --no-deps --wheel-dir dist
.\.venv\Scripts\python.exe tools/audit_wheel.py dist/obliviousmic-0.3.3-py3-none-any.whl
.\.venv\Scripts\python.exe tools/verify_release.py --candidate dist/obliviousmic-0.3.3-py3-none-any.whl --output TMPS/release-verification.json
```

从干净的构建目录打包，并先编译 WebUI。要验证跨版本升级，请用 `--previous <旧包路径>` 指定基线。

开发前端可运行 `npm run dev`，启动后端时在 `serve` 后添加 `--dev-origin http://127.0.0.1:5173`。

</details>

## 许可证

框架、内置基础模块和内置主题代码使用 Apache-2.0。可选模块、模型和依赖遵守各自的许可证，例如文本翻译模块使用 GPL-3.0-only。[LICENSE](LICENSE) · [NOTICE](NOTICE) · [Masquerade 主题署名](src/obliviousmic/web/themes/obmic-masquerade/NOTICE)
