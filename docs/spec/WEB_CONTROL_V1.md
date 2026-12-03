# P5 local control API and WebUI

FastAPI/Uvicorn 仅监听 127.0.0.1／::1。serve 默认不启用令牌验证，WebUI 自动连接，HTTP API 和 WS 无需令牌。
启动时加 `--token` 随机生成本次令牌，或 `--token TOKEN` 使用指定的非空、无空格可打印 ASCII 令牌。
`create_app(token=None)` 同样默认关闭验证；显式传入令牌则启用。
启用后，URL fragment 不进入 HTTP 请求／访问日志，登录换取 HttpOnly、SameSite=strict Cookie。
两种模式的 HTTP/WS 均检查 loopback Host 和 Origin，开发来源需显式允许。
上传使用随机 ID、格式／大小约束及受管理目录；下载仅接受已发布任务 ID，不提供任意本机路径 HTTP API。
控制路径 `/api/v1`，推送 `/ws/v1/events` 每秒发送指标，无 PCM、声纹向量或模型权重。

WebUI 支持可扩展语言目录，当前为 zh-CN／en。首次选择语言后进入主页，主页显示全局档案、设备路由、
系统版本和实时指标；模块设置侧栏展开已安装模块，提供完整参数及模块声明动作；设置页控制语言和撤销步数。
新增语言需要添加 frontend/src/locales 目录中的消息文件、translations.ts 注册项及后端 LANGUAGES 声明。
新语言消息应与基础中文目录保持同一组键。

React + XYFlow 展示 Audio／Metadata／Control 端口。前端检查类型、单 producer、无环；后端重验完整图和格式。
端口采用两次点击连线，允许输入端先点；CAD 准星／虚线跟随光标，24 CSS px 内的兼容端口吸附，
类型不匹配、重复 producer 和环路不吸附且点击无效。连线选中高亮，Delete 删除连线或选中模块及关联边。
图历史有界，拖动预览合为一步，Ctrl+Z／重做修改草稿；输入框保持浏览器自身编辑行为。
节点 position{x,y} 保存布局。草稿与活动 revision 独立，事务带 expected_revision，warm 默认，cold 明确选择。
实时参数使用 parameter_revision；Schema 驱动类型、enum、unit、min/max、secret/private、apply_policy。
处理图运行端点会话时可打开实时音频工作台。`GET /endpoint-devices/parameters` 读取当前运行实例的实时设置，
密钥输入框留空。原 `PATCH /nodes/{id}/parameters` 携带快照返回的 `session_id` 时，
将调整排队到下一数据块，限本次会话。保存时，`PUT /endpoint-devices/parameters` 核对会话、
草稿和参数表的修订号，只覆盖编辑过的字段。共享表更改会在引用它的处理图下次应用时读取。
Profile/Asset 使用选择器，动作由模块声明生成。CAM++／BSRNN 算法和动作属于模块，核心只提供能力与调度。

ModuleAction 声明 id/label/settings_schema/permissions/handler；ActionContext 提供 job/workdir/capabilities。
JobContext.progress/checkpoint/commit 报告进度、检查取消、提交结果。取消不能覆盖已提交资产／图／文件；
模型调用阶段间检查取消，不声称可强制停止 native 推理。

可信 Python ZIP 含 obliviousmic.module.json、settings.schema.json、actions.schema.json、runtime.py。
动作 schema 示例（handler 是同一 runtime 模块内的函数，接收 context,args）：

```json
{"actions":{"check":{"label":"检查","handler":"check_action","settings_schema":{"type":"object","additionalProperties":false,"properties":{}},"permissions":[]}}}
```

动作可声明 audio.read、asset.read、profile.read、profile.write、resource.acquire；服务只注入声明能力。
Python 仍有 OS 进程权限，能力清单不是沙箱。公开目录的安装按钮点击确认信任所示来源，
安装请求携带 trusted=true；本地包仍需勾选信任代码后才能选择文件。
保留 core./org.obliviousmic. 命名空间；ZIP 路径逃逸、符号链接、重复项、过量文件／解压体积拒绝。
旧包校验现有依赖。新版 Python 包可声明自动准备依赖，Python worker 也可自带可移植环境。代码、公共模型与私有资产分别管理。运行入口见 [Native / Process Runtime](FOREIGN_RUNTIME_V1.md)。
多版本共存；活动／准备中／LKG 引用的版本禁止卸载，卸载永久删除所选代码版本、保留 Profile 和公共模型资产。
索引失败回退注册表与文件位置。每次加载独立 Python namespace，启动按 file_hashes 验证。

JobManager 限制并发及 128 条历史，queued/running/final 原子持久化，细粒度进度保留内存。
重启把中断任务标为 ServerRestarted，完成离线结果恢复下载 ID。消费后释放上传副本，失败只清理本任务部分输出。
上传副本不是本机原输入；注册、烧录和离线任务不修改用户原文件。

DeviceHost 独立于 Runtime：控制面枚举／协商／开关设备；capture callback 只复制到预分配有界 slots，
playback callback 非阻塞读预分配环、欠载填零；Graph 在 worker 执行。
丢块标记新 epoch，切图清空旧输出；断连／worker 错误静音并关闭流，未停止的 worker 阻止再启动。
路由持久化，服务重启先恢复格式再验证 LKG。跨设备 adaptive clock drift、自动重连、自建虚拟驱动未实现。

指标含 revision/LKG/epoch、CPU/RSS、资源预留／引用、模块声明延时／服务与 RTF p50/p95/p99、
DAG 调度等待／待处理帧、设备缓冲／欠载溢出。每项保留最近 512 次调用；服务 RTF 是处理耗时除以该输入媒体时长。
异步截止时间涵盖已提交工作，完成结果超过调度预算也拒绝；未完成工作超时停止路线且不原音回退。
预算是估算，CPU 按逻辑核心累计，均来自当前会话，不代替既有 benchmark。推送移除模块配置，
下载清单遮蔽 private/secret 并保留编译 hash；恢复依赖完整本机 LKG。

配置端点：GET /workspace；PUT /workspace/configuration（change、expected_revision）；
POST /workspace/activate（profile_id，null 表示默认工作区）；GET/PUT /preferences；GET /system。
配置、图／节点、设备及模块动作写入带 X-Workspace-Id（默认工作区为空字符串），活动档案发生变化返回 409。
GET /workspace 即使携带旧档案头也允许读取，供用户主动重新加载。模块卸载检查所有档案的稳定图引用。
OwnerMic 档案迁移路由和功能已移除，模块代码 ZIP 安装仍是单独保留的原生模块功能。

官方目录与声明式初始化见[模块分发](MODULE_DISTRIBUTION_V1.md)。`GET /module-catalog` 返回核验过的官方目录。
`POST /module-catalog/{id}/install` 接受 `trusted: true` 和卡片所示的 `sha256`。
包安装检查 Module API、平台／架构、依赖、包来源和完整性，模块声明的本体版本范围用于显示提示。
GET /modules/{id}/setup 可指定 profile_id；POST /setup/prepare 准备已明确获许的资源；
POST /setup/import 需要声明可本地导入的角色、file_id、authorized=true，并在完成后释放上传副本。
这些写入同样核对 X-Workspace-Id。

WebUI 通过 `POST /api/v1/packages/search` 查询模块和主题。首次请求传 `local_first: true`，
先返回随程序分发的官方目录和本地缓存。若返回 `online_pending: true`，用 `next_cursor` 发起一次续查，
更新已展示的同源版本并填满本页剩余名额。后续加载继续使用游标，页大小在首次请求时固定。
在线安装使用 `POST /api/v1/packages/install` 和对应搜索结果的 `selection_id`，安装模块时同时提交 `trusted: true`。
ZIP 导入使用上传返回的 `file_id`。来源、摘要和模块声明在代码导入前核对。

## Named device and paced-file sessions

Metrics and WebSocket reports include `requires_named_device_controls`, computed
from the applied plan using the same predicate as the legacy device API guard.
The home page replaces legacy routes/start/stop with the endpoint session panel
when this flag is true. Unsaved draft topology does not select a different host.

`GET /api/v1/endpoint-devices` reports the applied graph's endpoint formats,
`endpoint_types`, device inventory and current session counters. It does not use an
unsaved draft to bind devices. `unsupported_endpoints` identifies roles that need
the offline/custom host, currently file outputs and arbitrary metadata sources.

`POST /api/v1/endpoint-devices/start` takes the applied `graph_revision` and optional
uploaded file IDs. It uses the saved device choices for that graph and checks the
optional `workspace_profile_id` against the active workspace. An endpoint with no
saved choice uses the system default.

```json
{"graph_revision":3,"files":{"clip":"upload-id"}}
```

Save device choices through `PUT /api/v1/endpoint-devices/routes`. Existing clients
may supply `inputs` and `outputs` on start to initialize unsaved device choices.
Values supplied for saved choices must match them. Bind every `core.file_source`
to an upload ID. File IDs
must already belong to the upload registry; HTTP callers cannot supply server
paths. Inputs support up to eight WAV/FLAC files, 8–192 kHz and 1–8 channels, in
addition to the existing device limits. Actual file formats are negotiated through
the normal named-endpoint transaction. No file path or upload ID is saved into the
graph or remembered device routes.

Files are read in bounded blocks paced by the session clock. EOF closes only that
source and drains its dependent branch; independent microphones and text inputs
remain live. File-derived playback uses a separate queue without latency trimming
or clock correction that would discard samples. After the graph delivers all tail
packets, an output reports `eos`; after the queue empties it reports `finished`.
Partial final device callbacks count `tail_padding_frames` separately from genuine
underruns. A session stays open until the user stops it. Stop immediately mutes and
discards remaining playback; it is not a graceful EOS operation.

Uploaded files transfer to session ownership before the start job is queued. A
cancelled or failed start releases them. Each file is removed after EOF or stop;
shared upload IDs remain until every reader has closed. Failed cleanup blocks a new
start and can be retried with stop. Session reports contain endpoint IDs, progress
and counters, not local paths or transcript content. Explicit caption reads retain
the existing private-data behavior.

`POST /api/v1/endpoint-devices/text/{endpoint}/end` ends a running text source.
The worker receives EOS after all previously accepted text, waits for its queued
module work and drains downstream audio. Repeated requests are idempotent; later
text submissions are rejected until a new session starts. A full input queue
rejects EOS without closing the source, allowing a retry. It does not close other
inputs or immediately stop playback. Reports expose `closed_text_inputs` (EOS
accepted), distinct from output `finished` (audio actually played).
