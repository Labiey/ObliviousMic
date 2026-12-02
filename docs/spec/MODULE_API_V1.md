# Module API v1 (P1)

SDK 与 OwnerMic 工程独立；插件通过 `ModuleRegistration(Manifest, settings_schema, factory)`
向 `ModuleRegistry` 显式注册。manifest 的 runtime entrypoint 为描述信息，不能自动执行任意导入。
支持 API 范围 `min <= 1.0 < max_exclusive`；manifest/schema 被拒绝时还未加载资源。
机器可读声明位于 `src/obliviousmic/schemas/module-manifest-v1.json`，设置 schema 注解契约为
`src/obliviousmic/schemas/settings-v1.json`。注册时保存设置 schema 的独立只读快照。

枚举字段可使用可选注解 `enum_labels` 提供显示名称，例如
`{"azure": {"zh-CN": "Azure 翻译", "en": "Azure Translator", "ja": "Azure 翻訳"}}`。
也可直接提供字符串标签。WebUI 按当前语言、英文、枚举原值依次回退；保存的仍是原始枚举值。

实时音频工作台只读取运行实例所用版本的 `apply_policy: "hot"` 字段，并用
`visible_when` 判断当前配置下适用的字段。可通过可选的 `workbench_control` 标注快捷控件。
`"field"` 使用标准输入框、下拉或开关。`"fader"` 和 `"knob"` 分别提供竖向推子和横向拖动的旋钮，
适用于有 `minimum` 和 `maximum` 的数值字段，步长可用 `ui_step` 指定。
有适用的快捷控件时，卡片显示这些控件和「全部 N 项」，展开后可调节所有适用的实时参数。
省略注解时，卡片直接显示所有适用的实时参数。注解沿用已有的 `update_parameters()` 调用与校验。

Audio 使用连续 `float32 [frames, channels]`、确定的 AudioFormat、有理数秒 `Fraction` 的
media_start、stream_id、epoch_id、sequence、flags。输入视图只读，消费者输出自行拥有的缓冲。
Metadata 描述观察区间和 availability monotonic time；Control 描述生效媒体时间和迟到策略。
PythonAdapter 验证类型/端口/协商格式/stream/epoch，允许分析模块只输出 Metadata。
`preferred_block_frames` 是分块网格与偏好，不是固定调用长度。已经就绪的连续音频可以
在不超过 `maximum_block_frames` 的前提下合并交付，避免把 48 kHz 的每个 10 ms 输入
反复拆成 160 帧小包。声明 `exact_block_frames` 的模块仍严格使用固定块长；分块不等待
额外音频，残余长度、EOS、帧数和媒体时间保持原契约。
P2 调度范围仅串行 Audio；Metadata/Control 的调度在 P3。

生命周期：CREATED → PREPARING → READY → RUNNING → DRAINING → STOPPED → DISPOSED。
prepare/process 等模块异常进入 FAILED，调用者获得带实例/方法名的 ModuleExecutionError。
reset 清理流状态但保留配置并返回 READY；prepare 失败没有有效 context，只能 dispose。
所有实例调用通过锁串行化；禁止在设备回调执行模块。进程内 Python 权限不是 OS 沙箱。

接口：describe、prepare、start、process、update_parameters、report_latency、flush、reset、stop、dispose。

实时参数更新先排队，在下一次 `process` 调用前生效；异步请求执行期间，排队不会等待该请求结束或阻塞图控制。模块可选实现 `validate_parameters(完整合并设置)`：该函数只做纯配置检查，不修改实例、不访问网络、不获取处理锁。它的异常会拒绝更新并保留现有模块，而不是标记模块执行失败。真正的 `update_parameters` 仍与 `process` 串行执行，须保持短时、无网络请求。
Python 模块可选实现 `report_monitor()`，快速返回最多 32 个标量统计字段，不能执行 I/O 或模型推理。
适配器只接受有限数值、布尔值、空值与规定的 `reason` 状态，忽略其他内容；监控异常不会改变音频生命周期。
当前 Gate 通过该可选接口报告平滑置信度、阈值和开关原因。已有模块不实现此接口仍可运行。
PrepareContext 只含协商格式、模式与明确提供且已声明的能力；模块不能操作全局图/设备。
settings 使用 JSON Schema、default、apply_policy=hot|reprepare|restart，未知字段拒绝。
安装的 Python 模块类可选提供静态 `validate_settings(config)`，用于跨字段约束；
注册器会在保存、准备和提交实时参数前调用它。必须无 I/O、无副作用，不得在这里加载模型。
ControlEvent 的 `apply_next` 迟到策略会把指令从接收端尚未输出的下一个音频块生效，
保留布尔值，不回写过去的音频；Gate 超时由本地接收时间记录，不给指令增加有效期字段。
热更新要求 expected_revision；只允许一个待提交变更，下一次 process 块边界生效并推进 revision。
WebUI 可通过 `POST /api/v1/nodes/{node_id}/preset` 传入 `preset_id`、`preset_revision`、`expected_revision`（运行节点参数修订）和 `configuration_revision`（当前处理图修订），保存该节点的参数表引用并排队热参数。必须匹配运行中的模块版本；新表的非热参数与运行值不同时拒绝切换，保留当前运行图。其他节点、连线和布局不随该操作覆盖。接受的下一次请求配置会带参数表 ID 持久化至 main 的参数覆盖记录，即使还未输入下一句就退出，重启也能恢复；当前在途请求仍用原设置完成。
本阶段仅参数边界生效；跨节点事务、持久化和图结构热切换属于 P4。

EOS 由调用 flush 表达；FlushResult 包含 outputs 和 drained。
合法零输出不代表失败；每次 flush 在调用上限内，输出尾部受 max_tail_frames 限制，防止无限排空。
report_latency 使用有理数秒，固定/可变明确。资源加载只在 prepare，不在 process。

契约测试：`python -m pytest tests/contract`。性能与设备测试继续使用冻结的 P0 证据。

0.2.0 的可选 setup/resources 声明及 `advanced` 设置注解见
[模块初始化与分发](MODULE_DISTRIBUTION_V1.md)。旧模块省略新声明仍可注册；注册元数据保存独立只读快照。
外部模块应使用 `obliviousmic.sdk.declaration`，不依赖本体私有 plugins 实现。
