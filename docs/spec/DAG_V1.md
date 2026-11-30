# P3 Typed DAG worker

Graph JSON 中 execution=dag 选择 DAGCompiler/DAGRuntime；省略仍使用独立 P2 串行执行器。
验证 source/sink、DAG 无环、源到 sink 连通、必需端口、Audio/Metadata/Control 类型以及每个输入
只有一个 producer。通过显式 Merge 汇合，普通输入不允许隐式多写者。

音频边按端口协商 rate/channel/block，完全相同的源端口转换链复用流状态/输出；模块实例状态独立。
按拓扑层向 worker pool 提交无依赖节点，所有实例由 PythonAdapter 保证非重入。
Realtime 中声明 async_process 的分析节点有独立 job id、generation 和有界 pending queue；
离线按依赖等待分析结果。执行 deadline 和 queue 预算显式可配置，超过预算停止路线，不原音回退。
EOS 排空异步任务和 source 转换链，逐节点向后递送尾部再排空其边/下游，重复 EOS 不重复输出。

同一输出可直接连接多个输入，以只读 PCM fanout 分发，无需复制节点。
core.merge 支持 2～8 路加权混音，按 Fraction 媒体位置对齐不同分块并有界缓存。
每路 inN_gain 默认 1，总 gain 默认 1；normalize 默认开启，按实际连接数平均（不是按增益和归一化）。
core.split/core.mix 已移除，不注册旧模块，也不自动迁移旧图。
Latency.content_delay_seconds 与可用性延迟不同；Merge 准备时为较短内容延迟分支插 DelayAligner，
最多 queue_limit_frames，非整数采样补偿拒绝而不偷改 PTS。SoXR/BSRNN 缓冲等待不当作内容偏移。

core.gate 只接受布尔 control，处理音频门控与增益渐变；身份平滑和开关阈值由 CAM++ 管理。
控制按 effective_from 与优先级选取，同时间同优先级选择最后收到的一条。迟到 apply_next 从未输出的音频开始生效。
control_timeout_ms=0 沿用最后指令；非零时重复 true 也刷新计时，超时立即静音。
onset_protection_ms 默认 200，0～1000、10 ms 步长。常驻缓存门控前的 PCM，拥有独立副本；
启动输出等长预填充静音，正常流每输入一帧就输出一帧；内容延迟声明给 Merge，不伪造媒体位置。
对原音频 t，取 t 时的最近指令，或已收到且位于 (t, t+保护时长] 的有效开门指令。
同时间仍按优先级与收取顺序取唯一获胜指令。正常关门不提前到缓存开头，起音回溯只影响未输出音频。
watchdog 实时按当前播放视野内最近指令的本地接收时刻计时；离线按媒体时间推进，保证结果可复现。
超过当前音频视野的未来指令不会续期当前许可。reset 清空控制及缓存，EOS 补完预填充并排出原音频尾音。
开启保护时，未及时收到指令的最老帧在固定输出截止点静音，不延长等待；
max_wait_ms 只在 onset_protection_ms=0 时显示并用于首次指令等待。
迟到 Control 遵守 mute/stop_route/discard/hold_previous/apply_next。旧 epoch 不影响新流。
首次指令缺失和启用的 watchdog 超时立即清零包络，不通过旧 fade-out 泄漏未验证音频。

worker 从不在设备 callback 内运行；Python/native 推理无法被线程强制终止，超时实例隔离并延迟释放，
不能把线程池说成进程沙箱。可用性/分支补偿数据通过 report 暴露，不把历史 benchmark 当新测量。

具名运行器提供 end_sources([source_id, ...])，显式结束有限输入而不关闭其他源；
重复结束幂等，结束后再次注入该源失败，显式 reset 才重新开放。源转换链只排空一次。
节点在全部上游 producer 结束、process/pending/inbox 排空后，才开始有界 flush。
flush 在工作线程执行，由空 process_endpoints({}) 轮询结果；不会为等待 ASR 最后一段而阻塞另一麦克风。
汇聚节点仍等待所有上游，不自动填充静音或截断不等长尾音。异常／超时保持停止路线的策略。

尾部 PCM 在再次 flush 或整体 stop 前复制到宿主所有的缓冲，已消费的 Future 不长期保留语音结果。
分支结束只完成数据排空；字幕窗口等模块在整体 stop/dispose 时才关闭，最后一句仍可按期限显示。
报告提供 ended_sources、ended_sinks 和 ending_nodes；有限输出收到全部尾部后还需等待其独立播放队列排完。
flush_endpoints() 仍是阻塞的全图 EOS，兼容旧调用，并停止全部节点；stop 不等于 EOS，也不保证待播内容播放完。
