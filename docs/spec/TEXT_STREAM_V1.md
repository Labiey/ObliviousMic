# Timestamped text stream v1

文本使用现有 MetadataPacket 传输，端口 kind=metadata，不改变 Native C ABI 或进程 wire 协议。
Python SDK 提供 TextSegment 与 TEXT_SCHEMA；原生模块可产生相同 metadata JSON 内容。

模块可为 `kind: "metadata"` 的端口声明 `metadata_schema`，其值对应
`MetadataPacket.value.schema`。文本端口使用 `org.obliviousmic.text.v1` 和
`schema_version: 1`。编译时检查已声明的协议和版本，运行时检查数据包。
旧模块可继续使用未声明 `metadata_schema` 的端口，连接到已声明端口时按该端口要求验证。
通用 `core.metadata_source` 用于其他元数据协议，发送字幕文本时使用 `core.text_source`。

value 字段：schema=org.obliviousmic.text.v1、id、text、language、final、revision。
observed_start/end 是原始媒体中的有理数秒；available_at 是结果可用的单调执行时间，两者不可互换。
stream_id/epoch_id 沿用图上下文；默认 private=true，不进入指标广播或普通日志。

同一语句以 id 标识；部分结果使用 final=false，相同 id 的更高 revision 修订已有字幕，
final=true 表示可提交给 TTS。下游应按 stream/epoch/id/revision 去重，epoch 切换丢弃旧流状态。
允许空文本用于明确清除修订，单段最多 16384 字符，拒绝 NUL、负时间、倒序区间、非布尔 final 和负 revision。

```python
from fractions import Fraction
from obliviousmic.sdk import TextSegment, PortBundle

segment = TextSegment("utterance-1", "你好，世界", Fraction(0), Fraction(3, 2), "zh")
packet = segment.to_packet("asr")
result = runtime.process_endpoints({"keyboard": PortBundle({"text": (packet,)})})
```

DAG 外部输入 core.text_source 的输出端口为 text；core.text_sink 输入端口为 text。
两者校验 v1 文本协议，core.metadata_source/core.metadata_sink 可用于其他 metadata 协议。
多输入以 process_endpoints({source_id: PortBundle}) 送入当前就绪端点，空字典轮询异步结果；
输出按 sink_id 分组，flush_endpoints() 保留各输出端口的 EOS 尾部。
每个音频端点有独立格式和连续 PTS，共用图 stream/epoch；多输入发生断流时由宿主统一 reset。
旧单音频接口 process/flush 不接受多端点图，防止漏掉某个输出或把文本当成 PCM。

端点接口已实现；设备宿主、WebUI、ASR/TTS 和悬浮窗模块仍在后续整合中，不能把本协议视为完整产品验收。
