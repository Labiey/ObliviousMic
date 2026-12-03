# ObliviousMic

[English README](README.en_us.md)

ObliviousMic 是本地模块化音频工作台。通过处理图连接麦克风、应用音频和多个输出设备，并按需加入降噪、声纹门控、语音识别、翻译和语音合成。
WebUI 支持中文、英文、日文及可安装的 ZIP 主题。框架与基础处理模块使用 Apache-2.0；可选模块通过[官方模块仓库](https://github.com/Labiey/ObliviousMic-Modules)独立分发。

当前正式版本为 **0.3.2**。

## 安装并启动

面向 **64 位 Windows 10／11**，框架支持标准 CPython **3.11–3.15**。需要本地 AI 模型时目前使用 **3.11–3.14**，新电脑建议先用 Python 3.12 x64。应用音频输入要求 Windows build 20348 或更高；全局快捷键、悬浮窗和声卡能力依赖本机环境。支持范围不等于全部系统组合都已实测。

### 从源码安装

将源码完整解压到可写目录，例如 `C:\ObliviousMic`，在包含 `pyproject.toml` 的项目根目录打开 PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[web,devices,loudness,models,speech,translation]"
.\.venv\Scripts\python.exe -m pip check
```

不要从开发机复制 `.venv`。上述命令无需激活虚拟环境，也无需修改 PowerShell 执行策略。
依赖组合包含 WebUI、声卡访问、Loudness、ONNX 模型运行支持，以及 Whisper 的 `speech` 和文本翻译的 `translation` 依赖，但**不会自动安装外部模块**。完成后仍需在模块库安装对应模块。

Python 3.15 的基础安装可使用 `.[web,devices,loudness,translation]`，wheel 安装选用相同的 extras。需要本地推理时，按对应模块的文档选择匹配的 Python 版本和依赖。

Git 源码不包含编译后的 WebUI。安装 Node.js 22.12+ 后执行：

```powershell
Push-Location frontend
npm ci
npm run build
Pop-Location
```

构建结果应在 `src/obliviousmic/web/static/index.html`。只有明确附带预构建 WebUI 的测试 ZIP 才能跳过构建；不要假定任意源码 ZIP 已包含它。

启动：

```powershell
.\.venv\Scripts\python.exe -m obliviousmic serve
```

在浏览器打开终端显示的地址，默认是 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。保持终端运行，Ctrl+C 退出。后续启动只需最后这条命令。
源码不分发个人 `start.cmd`；现有本机启动脚本可继续使用。

### 从 wheel 安装

wheel 已含编译好的 WebUI。下载后在 wheel 所在目录执行以下命令。[GitHub Releases](https://github.com/Labiey/ObliviousMic/releases)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install ".\obliviousmic-0.3.2-py3-none-any.whl[web,devices,loudness,models,speech,translation]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m obliviousmic serve
```

这两种方式均需要联网安装 Python 依赖。wheel 不包含 Python、个人配置、密钥、外部模块和模型权重，不是离线安装器。

### 启动选项

| 选项 | 用途 |
| --- | --- |
| `--data-dir 路径` | 指定数据根目录，默认使用启动目录下的 `.\data` |
| `--port 8766` | 更换端口，浏览器跟随终端显示的地址 |
| `--token` | 启用可选访问令牌；默认免令牌，仅监听本机 |
| `--token YOUR_TOKEN` | 使用指定令牌；不要将真实令牌写入仓库 |

这些选项都放在 `serve` 后面。不要用两个进程同时访问同一个数据目录。
如需完整参数，运行 `.\.venv\Scripts\python.exe -m obliviousmic serve --help`。

## 第一次使用

1. 在 Windows 麦克风隐私设置及安全软件中允许本虚拟环境的 Python 访问麦克风。
2. 新安装／新建处理图从 **`capture_1 → device_sink_1`** 开始，不默认插入音量均衡。按需添加模块及连线。
3. 「保存当前配置」只记住编辑；「验证并应用」准备模型并切换 main，失败时不替换原已应用线路。
4. 在主页「已应用图的输入与输出」选择本机设备，再点「启动端点会话」。应用成功与实际声卡打开是两个阶段。
5. 观察输入／输出电平、声纹置信度、节点耗时及丢帧／欠载计数。停止设备后修改线路；插拔设备后可刷新音频设备列表。

默认仅显示 WASAPI 设备；在「设置与支持」可开启完整列表。跨电脑的设备编号、名称、采样率及通道数可能不同，需要重新选择。

若需要把处理结果送入游戏／聊天软件，可自行安装 [VB-CABLE](https://vb-audio.com/Cable/)：ObliviousMic 输出选择 **CABLE Input**，游戏麦克风选择 **CABLE Output**。
首次测试建议使用耳机，避免扬声器反馈。

## 模块与额外依赖

内置处理模块包括音频延迟、门控、合并、音量调节和音量均衡。输入输出节点支持声卡、文件、文本、应用音频和快捷音效。

在「模块库 → 安装新模块」搜索官方或社区模块，也可从[官方 Releases](https://github.com/Labiey/ObliviousMic-Modules/releases)下载 `.obmic.zip` 后导入。安装前核对包的声明、来源、大小和 SHA-256。

声明了 `requirements.txt` 的模块会自动准备缺失的 Python wheel，包内依赖齐全时可离线安装依赖。已有依赖由本体和模块共享，版本冲突会在安装任务中显示。旧式模块包按模块说明手动补装依赖，重启后端后再安装。服务设置和模型准备请参阅[官方模块仓](https://github.com/Labiey/ObliviousMic-Modules)或相应作者的文档。

框架的 `models`、`speech`、`translation` 和 `openvino` extras 可按需安装。源码用户在框架项目目录运行 `.\.venv\Scripts\python.exe -m pip install -e ".[openvino]"`。wheel 用户可改为安装同一 wheel 路径并附上相应 extras，如 `.\obliviousmic-0.3.2-py3-none-any.whl[openvino]`。

查阅[模块与处理图使用指南](docs/guides/MODULES_ZH_CN.md)了解内置节点、模块入口和接线示例，[搜索和安装指南](docs/guides/PACKAGE_DISCOVERY_ZH_CN.md)说明安装状态与来源核对。

## 图、参数与模型如何保存

配置分为**处理图**与**模块参数表**两套，模型档案在对应模块内管理，没有独立全局配置页。
每个模块至少保留一份普通可编辑的参数表；新建表从模块声明默认值开始。多个节点引用同一表时共享参数，需要不同设置就新建不同表。

- 「保存设置」保存参数表；支持热更新的字段可用「保存并更新实时参数」更新当前运行图中的引用节点。
- 「保存当前配置」保存图结构、参数表引用与线路设置；「验证并应用」才让新配置生效。图只保存 preview 和 main，不按每次修改累积历史版本。
- 模型档案跨模块代码版本复用。在模块编辑区管理初始化、档案选择和完整性。各模块所需的模型或服务在对应指南中说明。
- 安装新版模块后，已有图中固定的版本不会自动替换。显式「更新此节点」，核对设置和端口，再验证并应用。清理旧模块只删除无引用代码版本，保留共享模型与有效参数表。

以下路径相对于数据根目录。默认使用启动时工作目录下的 `.\data`，可用 `--data-dir` 指定其他位置。

| 路径 | 内容 |
| --- | --- |
| `graphs/index.json`、`state/active_graph.json` | 命名图清单与当前选择 |
| `graphs/<图 ID>/preview.json`、`graphs/<图 ID>/state/main.json` | 保存配置与已应用配置 |
| `graphs/<图 ID>/state/endpoint_device_routes.json` | 各输入／输出端点设备选择 |
| `modules/<模块 ID>/presets/` | 模块参数表及本地私密参数 |
| `modules/<模块 ID>/resources/`、`profiles/`、`assets/` | 受管理模型、档案元数据和资产缓存；可跨代码版本复用 |
| `plugins-data/`、`themes-data/` | 安装的模块代码和主题、主题设置 |
| `tmp/` | 后端及其工作进程的运行临时文件 |
| `logs/` | 每次启动生成一份诊断日志，文件名包含启动时间，如 `backend-2026-11-19_20-15-32.123456.log` |

用户数据目录包含私有参数和本机状态。升级与回退步骤见[更新与恢复](docs/guides/UPGRADE_ZH_CN.md)。

## 常见问题

- **网页显示 `webui_not_built`**：源码安装尚未构建 WebUI，或测试包未附带静态文件。运行前端构建。
- **验证通过但启动失败**：验证准备模块，启动才打开本机设备；检查设备选择、权限／安全软件弹窗、采样率／通道和端口占用。查看带时间戳的任务记录。
- **运行中退出**：打开 [运行诊断](http://127.0.0.1:8765/health) 查看当前状态、故障节点和错误码，也可在「历史日志」中打开完整日志。日志自动写入 `.\data\logs`，终端会打印本次日志路径。默认保留 20 份（含当前日志），可在「设置与支持」调整，旧日志会按保留份数自动清理。日志省略请求内容、音频和第三方异常原文。
- **下载证书错误**：Windows 下载使用 `truststore` 的原生证书链；更新依赖并检查系统证书、代理或安全软件设置，不要关闭 TLS 校验。
- **实时处理跟不上**。在运行指标中查看各节点的耗时、输入队列和设备欠载。根据模块指南调整线程或后端，并在自己的线路中复测。

## 开发与验证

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
.\.venv\Scripts\python.exe tools/audit_wheel.py dist/obliviousmic-0.3.2-py3-none-any.whl
.\.venv\Scripts\python.exe tools/verify_release.py --candidate dist/obliviousmic-0.3.2-py3-none-any.whl --output TMPS/release-verification.json
```

构建 wheel 前先编译 WebUI。`setup.py` 清理上次打包留下的包目录，`tools/audit_wheel.py` 检查 wheel 内的静态文件与 WebUI 入口一致。
CI 运行自动测试、前端构建和发行包检查，实机测试可按目标设备和线路另行安排。参见[验证工作流](.github/workflows/verify.yml)。
设备选择使用稳定标识，缺失设备不会被同编号的新设备替代。升级前只保存数字编号的选择需要重新选一次；详见[设备插拔与稳定绑定](docs/guides/DEVICE_BINDINGS_ZH_CN.md)。
发布验证脚本在两个隔离的临时环境中安装 wheel 和依赖，检查当前格式的新装、重启、升级及完整数据恢复。可用 `--previous <旧包路径>` 提供当前格式的基线。省略时使用同一 wheel 检查流程，报告会标明基线与候选包是否不同。

开发前端可运行 `npm run dev`，后端增加 `serve --dev-origin http://127.0.0.1:5173`。
框架支持 PythonAdapter、Native C ABI、共享内存 Process Runtime；进程隔离提供故障检测，不是操作系统权限沙箱。

开发接口见 [Module API](docs/spec/MODULE_API_V1.md)、[Graph](docs/spec/GRAPH_SCHEMA_V1.md)、[跨语言 SDK](docs/spec/FOREIGN_RUNTIME_V1.md)、[模块与主题声明](docs/spec/PACKAGE_DECLARATIONS_V1.md)和[主题包](docs/spec/WEBUI_THEMES_V1.md)。

## 许可证

框架、内置基础模块和内置主题的原创代码使用 Apache-2.0，见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。Masquerade 谱面装饰及预览的来源、署名和权利说明见[主题 NOTICE](src/obliviousmic/web/themes/obmic-masquerade/NOTICE)。
可选模块、模型和第三方依赖分别遵守自己的 LICENSE／NOTICE；例如翻译模块声明 GPL-3.0-only，不能由本体许可证覆盖。
个人录音、烧录模型、凭据、运行日志和本机临时文件不属于发行物。
