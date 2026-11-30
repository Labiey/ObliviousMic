# Timeline / Serial Runtime v1 (P2)

媒体时刻用 Fraction 秒表示，可由整数 source_sample_index/source_rate 精确构造。
每个 AudioPacket 包含 stream/epoch、sequence、media_start 和 frames；结束位置由格式精确推算。
SoXR 输出位置为起点 + output_frame_count/output_rate，而非累加浮点 timestamp。
保留滤波状态并报告动态待输出延迟；EOS 总帧数与有理比例误差不得超过 1 帧。
输出包含实际滤波尾部，不能根据暂时零输出误判失败。

GraphRuntime 为同步 worker，所有调用在实例锁下按序执行，没有无限任务队列。
设备 callback 需要另一个有界 I/O 宿主，不能直接调用此 worker；本轮不提供实时设备入口。
每次源 packet 最多 graph.max_input_frames（默认 65536）；内部 transfer 最多 1048576 帧
及 65536 packets，ChunkAdapter 残留少于一个块。超预算或模块错误停止路线并显式抛出异常。
服务时间的最近 512 次记录形成有界 telemetry，可报告 P50/P95/P99，未在本轮执行性能基准。

每条中间输出边与最终 sink 均验证协商格式、epoch 和精确连续的媒体时间，避免重采样掩盖
模块造成的丢帧/重叠。流式模块可缓冲和暂时零输出；后续输出仍须从该流正确的媒体位置开始。
epoch 更换必须明确 discontinuity（同 stream 只允许递增）或显式 reset。reset 丢弃前 epoch
所有节点缓冲与 pending 参数，不把旧数据尾部混入新流；持续计数记录整个 runtime 的 I/O。

EOS 按拓扑序：排空节点 i → 输出走所有后续节点的 process → 再排空 i+1。
模块 flush 调用次数/尾部帧数受 manifest 限制，系统适配器一次排空；重复 EOS 不输出重复数据。
短尾满足最低帧数时直接 process；exact/minimum 不满足时需 allow_partial_eos，否则拒绝整条路线，
不擅自静音补齐或丢弃样本。Loudness 默认没有 lookahead；非零 lookahead 输出 N+delay 帧，
保留开头延迟和真实尾部。FileSink 使用相同语义，不裁剪隐藏延迟。

prepare 加载资源并汇总模块延迟与分块等待上限；失败清理所有已准备实例。
start 开始流；process 接收输入；flush 正常结束；close 始终释放全部实例（亦支持 context manager）。
完整 Metadata 水位、Join、故障后持续静音、设备 drift/恢复和图事务留给 P3 及后续阶段。
