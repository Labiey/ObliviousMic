<p align="center">
  English · <a href="README.md">简体中文</a>
</p>

<p align="center">
  <img src="frontend/public/favicon.svg" width="72" height="72" alt="ObliviousMic logo">
</p>

<h1 align="center">ObliviousMic</h1>

<p align="center"><strong>A local audio workbench for Windows</strong></p>

<p align="center">
  Connect microphones, application audio, speech processing modules, and output devices in one processing graph.
</p>

<p align="center">
  <a href="https://github.com/Labiey/ObliviousMic/releases"><strong>Download a release</strong></a> ·
  <a href="#install-and-run">Quick start</a> ·
  <a href="#modules-and-extra-dependencies">Browse modules</a> ·
  <a href="#diagnostics">Diagnostics</a> ·
  <a href="#development-and-verification">Development</a>
</p>

<p align="center">
  <code>Windows 10 / 11 x64</code> · <code>Python 3.11–3.15</code> · <a href="LICENSE">Apache-2.0</a>
</p>

<p align="center">
  <a href="docs/media/webui-overview.png">
    <img src="docs/media/webui-overview.png" width="960" alt="Layered preview of the ObliviousMic processing graph, module library, and home page">
  </a>
  <br>
  <sub>WebUI preview · Processing graph, module library, and home</sub>
</p>

## Features

| Feature | What you can do |
| --- | --- |
| **Visual audio routing** | Route, split, and mix microphone audio, application audio, files, and text streams on the canvas. See sample rates at audio ports and select a resampling connection for conversion details. |
| **Live audio workbench** | Adjust supported module parameters during an active session with sliders, knobs, or numeric inputs. Apply changes for the session or save them for later. |
| **Speech processing and text streams** | Combine denoising, speaker-based gating, recognition, translation, captions, and speech synthesis. Choose local models or configure online services for your graph. |
| **Modules, themes, and diagnostics** | Install extensions from the module library, switch between Chinese, English, and Japanese, and install ZIP themes. View installation progress, failing nodes, and previous logs in task history and diagnostics. |

### Example processing graphs

| Use case | Example graph |
| --- | --- |
| Voice for games and meetings | Microphone → Denoising → Loudness Normalization → Audio Device Output |
| Live stream mixing | Microphone and application audio → Audio Merge → Audio Device Output or Audio File Output |
| Bilingual captions | Microphone → Speech Recognition → Text Translation → Floating Captions |
| Text to speech | Text Input → Online Text-to-Speech → Audio Device Output |

## Install and run

We recommend **64-bit Windows 10 or 11 with Python 3.12 x64**. The framework supports CPython 3.11–3.15. Use Python 3.11–3.14 for local AI models. Application audio capture requires Windows build 20348 or later.

### Install a release wheel

Download the `.whl` file and open PowerShell in the download folder. Replace the example filename with the one you downloaded. The wheel includes the built WebUI. [Download a release](https://github.com/Labiey/ObliviousMic/releases)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install ".\obliviousmic-0.3.3-py3-none-any.whl[web,devices,loudness,models,speech,translation]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m obliviousmic serve
```

### Install from source

Install Node.js **22.12+**. Extract the source to a writable folder, then open PowerShell in the folder containing `pyproject.toml` to install dependencies and build the WebUI.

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

By default, the WebUI listens on the local machine. Open the address printed in the terminal, usually [127.0.0.1:8765](http://127.0.0.1:8765/). Leave the terminal running and press `Ctrl+C` to stop it. To start it again, run the last command.

The extras above cover built-in processing, audio device access, and common model runtimes. Install optional modules from the WebUI's module library. A typical first installation needs internet access to download Python dependencies.

<details>
<summary>Python 3.15, optional dependencies, and startup options</summary>

- For Python 3.15, use `py -3.15 -m venv .venv` and the extras `[web,devices,loudness,translation]`. Follow the Python 3.12 instructions above for local inference modules.
- In a source checkout, use `pip install -e ".[speech,translation]"` to install the reference dependencies for Whisper and translation, or `pip install -e ".[openvino]"` for the optional inference backend. With a wheel, append the corresponding extras to the same wheel path.
- Floating captions require Python/Tk. Run `-m tkinter` with the virtual environment's Python to check that Tk is available.
- Use `serve --data-dir <path>` to select the data directory and `serve --port 8766` to change the WebUI port. Use `serve --token` to enable an access token or `serve --token YOUR_TOKEN` to supply one.
- Run `.\.venv\Scripts\python.exe -m obliviousmic serve --help` for all options. Give each concurrently running instance its own data directory.

</details>

## First audio session

1. In Windows privacy settings, allow Python to access the microphone.
2. Open **Processing graph**. The default route is **Microphone Input → Audio Device Output**. Add modules from the panel on the right and connect their ports.
3. Click **Validate and apply** to prepare the modules and switch to the new route. To keep editing, click **Save current configuration** to save a draft.
4. On **Home**, choose your devices under **Applied graph inputs and outputs**, then click **Start endpoint session**. Use headphones for a first listen and watch levels and runtime metrics on the home page.

Once the session is running, open **Live audio workbench** to adjust supported parameters. **Switch live parameters now** applies changes to the current session. **Save current settings** writes them to the graph or the associated parameter table.

To route audio to a game or voice chat app with VB-CABLE, select **CABLE Input** as the output in ObliviousMic and **CABLE Output** as the microphone in the other app. [VB-CABLE](https://vb-audio.com/Cable/) · [Audio device guide](docs/guides/AUDIO_DEVICES_ZH_CN.md) · [Application audio capture](docs/guides/APPLICATION_AUDIO_ZH_CN.md)

## Modules and extra dependencies

Built-in modules include **Audio Delay**, **Audio Gate**, **Audio Merge**, **Volume Control**, and **Loudness Normalization**. One audio output can feed multiple inputs. To mix multiple signals, route them into Audio Merge.

Search for and install extensions under **Module library → Install new modules**, or import an official `.obmic.zip` package. Downloads and installations run in the background while you edit the graph. Installation verifies the package declaration and SHA-256 checksum. [Official module repository](https://github.com/Labiey/ObliviousMic-Modules) · [Module packages](https://github.com/Labiey/ObliviousMic-Modules/releases)

| Module | First use |
| --- | --- |
| General Speech Denoising · DPDFNet | Includes lightweight and enhanced models. Select a mode after installation. |
| Speaker Recognition · CAM++ | Includes a public speaker model. Enroll your voice once to control the gate in a processing graph. |
| Target Speaker Separation · BSRNN | Provide a compatible ONNX template you have permission to use, then enroll your voice and initialize the model. |
| Speech Recognition · Whisper | Uses the `speech` dependencies and the bundled Whisper Small resources. |
| Online Speech Recognition | Configure an OpenAI-compatible service, Azure Speech, or Alibaba Cloud Model Studio. |
| Text Translation | Use the default engine without an API key or configure another supported translation service. |
| Online Text-to-Speech | Configure Alibaba Cloud Model Studio, Azure Speech, or DeepSeek. |
| Floating Captions | Check that Python/Tk is available, then connect a text stream to the caption module. |

The official catalog in the WebUI shows module versions. For modules that declare `requirements.txt`, the installer can fetch missing Python wheels. If the package includes all compatible wheels, it can install dependencies offline. The installation task reports shared dependency version conflicts. For older packages, install dependencies as directed by the author and restart the backend before installing the module. [Module discovery and installation](docs/guides/PACKAGE_DISCOVERY_ZH_CN.md) · [Module distribution](docs/spec/MODULE_DISTRIBUTION_V1.md)

## How graphs, parameters, and models are saved

Processing graphs store nodes, connections, and references to parameter tables. Nodes using the same table share its settings. Create a separate table for different settings. Manage voice enrollment, model profile selection, and integrity checks within each module. [Parameter tables and model profiles](docs/spec/VOICE_IDENTITIES_AND_PRESETS.md)

After installing a newer module version, use **Update this node** on an older node in the graph, then check its ports and parameters before validating and applying. [Module upgrades and recovery](docs/guides/UPGRADE_ZH_CN.md)

<details>
<summary>Data directory layout</summary>

The default data root is `.\data` under the working directory at startup. Use `--data-dir` to select a different folder.

| Path | Contents |
| --- | --- |
| `graphs/index.json`, `state/active_graph.json` | Named graphs and the current selection |
| `graphs/<graph ID>/preview.json`, `graphs/<graph ID>/state/main.json` | Saved draft and applied configuration |
| `graphs/<graph ID>/state/endpoint_device_routes.json` | Device bindings for inputs and outputs |
| `modules/<module ID>/presets/` | Module parameter tables |
| `modules/<module ID>/resources/`, `profiles/`, `assets/` | Managed models, profiles, and assets |
| `plugins-data/`, `themes-data/` | Installed modules and themes |
| `logs/`, `tmp/` | Per-startup diagnostic logs and temporary files |

</details>

## Diagnostics

Open **Settings & support → Runtime diagnostics and logs** or visit [local /health](http://127.0.0.1:8765/health) to see runtime status, failing nodes, error codes, and previous logs. Logs are written to `.\data\logs` by default. The app keeps 20 logs unless you change the retention setting.

| Issue | Where to check |
| --- | --- |
| Page shows `webui_not_built` | Run `npm ci` and `npm run build` in `frontend`, or install a release wheel with the built WebUI. |
| Graph applied, endpoint session fails to start | Check your device selection and microphone permissions, then open task history. Refresh the device list after plugging or unplugging a device. |
| Port already in use | Add `--port 8766` after `serve` in the startup command, then open the new address printed in the terminal. |
| Session stops or audio stutters | Look for failing nodes at `/health` and check node processing times, dropped frames, and underruns on the home page. |
| Module installation fails | Look in task history for missing dependencies, version conflicts, or download errors, then follow the module repository's instructions. |

[Device hot-plugging and stable bindings](docs/guides/DEVICE_BINDINGS_ZH_CN.md) · [Theme authoring](docs/guides/WEBUI_THEMES_ZH_CN.md)

## Development and verification

The current stable release is **0.3.3**. CI runs the framework tests, builds the WebUI, and checks the release packages. [Verification workflow](.github/workflows/verify.yml)

| Area | Reference |
| --- | --- |
| Modules and third-party runtimes | [Module API](docs/spec/MODULE_API_V1.md) · [Cross-language SDK](docs/spec/FOREIGN_RUNTIME_V1.md) |
| Processing graphs and text streams | [Graph schema](docs/spec/GRAPH_SCHEMA_V1.md) · [Text streams](docs/spec/TEXT_STREAM_V1.md) |
| WebUI and themes | [Web control API](docs/spec/WEB_CONTROL_V1.md) · [Theme packages](docs/spec/WEBUI_THEMES_V1.md) |

<details>
<summary>Testing, packaging, and recovery verification</summary>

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

Build the WebUI before packaging and use a clean build directory. To test an upgrade across versions, select the baseline with `--previous <old wheel path>`.

For frontend development, run `npm run dev` and start the backend with `serve --dev-origin http://127.0.0.1:5173`.

</details>

## Licensing

The framework, built-in modules, and built-in theme code use Apache-2.0. Optional modules, models, and dependencies follow their own licenses. For example, the text translation module uses GPL-3.0-only. [LICENSE](LICENSE) · [NOTICE](NOTICE) · [Masquerade theme attribution](src/obliviousmic/web/themes/obmic-masquerade/NOTICE)
