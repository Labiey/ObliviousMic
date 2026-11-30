# Offline v1 (P2)

`process_file(input, output, graph, registry, graph_runtime_v1=True)` 显式启用实验运行时。
FileSource 按 block_frames 读入 WAV/FLAC，构造整数位置对应的 Fraction PTS；没有墙钟等待。
相同 GraphCompiler/GraphRuntime 接受实时 worker 或 FileSource 的包；图逻辑与 EOS 语义一致。
CLI：`obliviousmic offline input.wav output.wav --graph examples/loudness.json`。
库用户显式注册可信模块；CLI 仅加载内置 Loudness，不根据图 JSON 导入 arbitrary entrypoint。

FileSink 的格式由图协商输出决定，WAV 保存 FLOAT、FLAC 保存 PCM_24；后者有量化精度损失。
lookahead 不裁剪，完整输出包含算法延迟的开头和 N+delay 尾部；重采样滤波尾部正常 drain。
空 WAV 支持；当前 libsndfile 空 FLAC 为无效容器，因此拒绝，不填造静音帧。
完成前复查编码帧数/格式与输入哈希；输入变化、process/flush/close 失败均拒绝交付。

音频与 JSON 清单先写同目录临时文件并 flush/fsync，处理成功和资源释放后才原子发布。
create-only 硬链接发布防止并发覆盖已有文件，要求本地文件系统支持硬链接（本机 NTFS）。
媒体/清单分别原子发布；普通异常会清理本次发布的文件。二者不构成跨文件 crash transaction，
进程恰在两次发布间崩溃可能留下完整音频但缺清单；P4 的持久事务恢复不在本轮范围。
禁止覆盖输入或已有输出/清单；parent 目录需存在。失败清理临时文件，保留输入。

默认 `<output>.processing.json` 包含输入/输出 SHA256、格式/帧数/编码、原始 Graph 快照、
编译哈希/自动节点报告、模块版本及设置 schema、准备延迟、运行统计、耗时、错误/丢帧字段。
成功任务严格检查 EOS/连续时间线，dropped_frames=0；失败抛出异常并不发布 completed 清单。
本机本地文件 CLI/库入口已实现；离线异步 HTTP job、任务取消、WebUI 和其它编码格式属于后续阶段。
