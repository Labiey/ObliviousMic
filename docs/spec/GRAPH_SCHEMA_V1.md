# Graph Schema v1 — P2 可执行子集

本文件记录保留的 P2 串行子集。P3 的 execution=dag、类型化边与并行语义见 DAG_V1.md；
P4 事务见 GRAPH_TRANSACTION_V1.md；P5 的独立设备宿主与 position{x,y} 布局见 WEB_CONTROL_V1.md。

版本化 JSON 定义 graph_id、revision、node instance id、module type/version、settings、edges。
`node.port` 指向具名端口，节点 id 不含点号。Schema 在 `src/obliviousmic/schemas/graph-v1.json`。
`core.source` / `core.sink` 为抽象端点；file_source/capture、file_sink/device_sink 是声明别名。
P2 提供库调用和 File I/O；不在设备回调运行任意模块，P5 增加独立声卡宿主。

GraphCompiler 为纯编译，无 factory 实例化/模型加载/文件 I/O。后端验证版本、实例唯一性、
端口、类型、完整 DAG 无环性、连通性、模块配置。P2 明确拒绝分支、Join、Metadata/Control
执行边；完整 DAG 执行在 P3。模块安装版本不符在准备前报错。

外部提供 input_format、desired_output_format、negotiated_output_format；后者是端点确认的格式，
P2 不声称查询过真实 WASAPI 端点。Sink settings 可声明 sample_rate/channels，默认同输入。
按串行路径保留上游可接受的格式，否则选择最近合法采样率/通道；不可满足约束直接报错。
仅需要转换的边插入 Resampler / ChannelMapper。N→1 默认 first（与旧 mono 路径一致），可选
average；1→N 复制单声道。其他 N→M 不擅自解释空间通道布局。

模块前插入 ChunkAdapter，按 exact_block_frames 或 preferred_block_frames 保持确定的块网格，
缓存残留有界。最低块约束的最后短块要求 allow_partial_eos；否则拒绝，不填补静音或丢尾。
每个自动节点报告插入原因、两侧格式和参数。report 保存 desired/negotiated 输出格式。
用户意图图和编译报告分开；规范化 JSON、默认设置、模块 manifest/schema、协商格式参与 SHA256。
CompiledGraph 是不可变计划；模块 prepare 和实际延迟汇总由 GraphRuntime 负责。

故障行为为 stop_route，错误不返回原音；mute_for_private_route 在 P2 也停止路线，持续静音
Fallback 与完整实时故障恢复属于后续阶段。没有结构热切换或自动回滚承诺。
