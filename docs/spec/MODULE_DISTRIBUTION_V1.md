# 模块初始化与分发 v1

本文规定框架与可选模块之间的包、依赖和初始化接口。模块专用的模型、参数与操作说明由[官方模块仓](https://github.com/Labiey/ObliviousMic-Modules)维护。包与远端仓库声明的字段见[模块和主题声明](PACKAGE_DECLARATIONS_V1.md)。

## 搜索、信任和安装

- WebUI 使用 `POST /api/v1/packages/search` 搜索模块和主题。带 `local_first: true` 的首次请求先返回随框架提供的目录和本地缓存。后续用游标完成在线续查和加载更多。社区仓库可使用 `obliviousmic-module` 或 `obliviousmic-theme` 标签。查看[控制 API](WEB_CONTROL_V1.md)和[搜索安装指南](../guides/PACKAGE_DISCOVERY_ZH_CN.md)。
- 在线安装调用 `POST /api/v1/packages/install`，提交搜索结果的 `selection_id`。模块安装需明确 `trusted: true`。导入 ZIP 时提交上传返回的 `file_id`。安装前验证来源绑定、声明、大小及 SHA-256，通过检查后才可导入代码。
- `GET /api/v1/module-catalog` 读取受信任的官方目录。此目录的兼容安装入口 `POST /api/v1/module-catalog/{id}/install` 接收 `trusted: true` 与卡片所示的 `sha256`。保留命名空间的本地包按已验证目录或随框架提供的快照核对 ID、版本、大小和摘要。
- 模块声明的本体版本范围用于提示。Module API、平台／架构、依赖和完整性仍按对应规则校验。安装器检查模块所选的 Python 环境，声明了 `requirements.txt` 的包可自动准备缺失的 wheel。模块代码以本地进程权限运行。
- 未安装卡片的准备提示来自作者声明和本体版本。已安装卡片检查本机依赖和声明的模型资源。云端账号所需的字段可由用户正常配置，准备检查只读取本地状态。

## 资源声明与准备

`resources.json` 为每个资源声明角色 ID、所属模块、`source_model_id`、`license`、`source_url` 和 `redistribution`。

| 资源类型 | 声明和验证 |
| --- | --- |
| 安装包内公共模型 | `bundled_path` 指向 `models/` 下的文件，`license_file` 指向附带的许可证，同时声明允许再分发、大小和 SHA-256。安装器校验后导入受管理缓存。 |
| 框架可下载的公共模型 | `auto_download` 需要允许再分发、HTTPS 下载地址、精确大小和 SHA-256。下载使用有界流、HTTPS 重定向检查和独立暂存。 |
| 用户提供的本地模型 | 通过 `local_import` 声明可导入。选择资源角色和有权使用的文件后，框架校验并保存本机来源、大小和摘要。 |

`POST /api/v1/modules/{id}/setup/prepare` 为缺失的可下载公共资源提交准备任务。`POST /api/v1/modules/{id}/setup/import` 接受声明允许导入的 `role`、上传的 `file_id` 和 `authorized: true`。任务完成后释放上传副本。模块或安装包内的模型许可证及来源说明随对应模块提供。

ObliviousMic 0.3.3 使用新版官方目录 `catalog/v2/index.json`。0.3.2 继续读取 `catalog/index.json`。本体随包保留已验证的旧版官方安装包摘要，支持在 0.3.3 中导入这些旧安装包。

## Python 环境与 wheel

`runtime.python.requires_python` 声明 PEP 440 版本范围。Python 模块与默认的 Python worker 使用
本体解释器。根声明可用 `"requirements": "requirements.txt"` 启用自动依赖准备，包内该文件接受具名
PEP 508 依赖和环境标记。设置索引、传递 pip 选项和按 URL 选源由安装器管理。
安装器合并 manifest 原有 `dependencies` 和文件中的约束，锁定已有库，先从 `wheelhouse/`
解析，缺包时从 PyPI 选兼容 wheel。冲突在写入环境前报告。新增库以原子发布的方式
存入本体虚拟环境的 site-packages，后续本体进程和模块共享这些库。

Python worker 可用 `runtime.python.environment: bundled` 声明包内的可移植运行环境。将解释器、
标准库、worker SDK 与依赖放在入口脚本同级的 `.venv/`，用 `runtime.python.executable` 指向
其中的解释器，并声明具体系统、架构及 Python 范围。本体在安装和恢复时验证包内环境并启动
协议握手。环境内容参加已安装文件的完整性校验。详见 [进程运行时](FOREIGN_RUNTIME_V1.md)。

## 档案、绑定和状态

`setup.json` 使用 `setup_version: 1`。`profile_required` 声明是否需要本机模型档案，`artifacts` 声明初始化产生的私有资产，`runtime_resources` 声明运行时用到的公共资源。`settings_bindings` 与 `action_bindings` 可以按角色补全空字段，用户明确提供的覆盖值保留。

`initialize_action`、`file_required` 与 `minimum_audio_seconds` 声明首次初始化所需动作及输入。条件 `requirements` 可以按当前设置追加档案、资产或必填设置。`initialize_when` 与 `initialization_fields` 控制初始化表单是否出现和所需字段。设置的 `visible_when` 与 `advanced` 控制表单展示，运行时仍校验必要输入。

- `GET /api/v1/modules/{id}/setup` 可带 `profile_id` 检查当前设置。`POST /api/v1/modules/{id}/setup/check` 可带未保存的 `settings`。返回配置、档案、资源与初始化状态，例如 `configuration_required` 或 `ready`。检查只返回缺少项和状态，保留提交给模块的私有值在请求范围内。
- `GET /api/v1/modules/{id}/asset-options` 可带 `profile_id`、`action`、`version`。候选按字段的资源角色、档案所有权及文件完整性过滤。初始化和运行字段各自列出适用资源，返回摘要和显示信息。
- 图验证、应用和离线处理由控制面补全参数。运行时通过 [Profile / Asset 接口](PROFILE_ASSET_V1.md)读取已准备好的资源。`obliviousmic serve --data-dir` 可以指定含这些资源及参数表的数据目录。

## 版本和删除

安装版本可以共存。图中的固定版本引用由用户显式升级并验证应用。

- `DELETE /api/v1/modules/{id}/versions/{version}` 卸载无引用的一个版本，要求还有其他已安装版本。共享模型、声音档案和参数表保留。
- `GET /api/v1/modules/{id}/removal-preview` 返回删除影响和确认值。将其作为 `confirmation` 提交给 `DELETE /api/v1/modules/{id}`。确认后移除该模块所有版本、专属资源和配置，从保存的 preview 删除相关节点与连接，使相关 main 失效。仍被其他模块引用的公共资产保留。
- 完整删除使用暂存和恢复记录，便于在失败或中途退出后恢复原状态或完成已提交的清理。有关用户操作见[模块与处理图使用指南](../guides/MODULES_ZH_CN.md)。

## 处理预算

模块处理声明可给出 `maximum_output_frames`（单次调用最多输出的音频帧）和 `maximum_pending_frames`（异步等待的帧预算）。取值范围为 1 到 1048576。未显式指定队列时，运行时结合模块声明与默认 65536 帧设置预算。显式队列预算优先，传输上限仍由对应运行时检查。
