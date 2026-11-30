# Graph Transactions v1 (P4)

TransactionManager 验证 expected_revision，纯编译、资源预检、prepare 和合成 PCM 健康探测均在控制面。
prepare 后 EOS/reset 保留已加载资源，下一次 worker 块边界重置到新 epoch；期间隔离新旧模型流状态。
VALIDATING → RESOURCE_CHECK → PREPARING → READY → COMMIT_REQUESTED → SWITCHING → VERIFYING → COMMITTED。
准备/非法参数失败 REJECTED，旧图不变。至多一个 prepared draft，可 cancel；状态记录最多 128 个。

warm swap 保留旧 runtime 到新图验证和 LKG 持久化成功。在验证期间旧图 shadow 消费输入以保持
PTS/状态连续，新图输出暂时静音；失败回滚旧实例，恢复失败则 SafeGraph，绝不原音直通。
LKG revision 快照先写入，最后原子更新 pointer；SHA 验证 startup 恢复，失败保留旧 pointer。
worker 不写磁盘，稳定快照和参数记录通过 control executor 保存。

超出配置资源预算返回 no_memory_for_warm_swap。policy=cold 是显式允许的短暂静音冷切换：
切 SafeGraph、释放旧资源，在控制面重新准备新图；失败重建旧快照或继续 SafeGraph。
事务安全不承诺无中断或保留神经网络内部状态。没有足够资源不能伪称 warm swap。

HOT 验证 JSON Schema 和可选纯 settings_validator，expected parameter_revision 防并发覆盖，
由 PythonAdapter 在模块块边界提交。记录实际 effective_from Fraction 和最终 settings/revision，
恢复 LKG 后再应用同 graph revision 的参数快照。REPREPARE/RESTART 必须走准备事务。
运行时 snapshot_definition 合并已生效 HOT 设置，设备路由重建与活动图读取不会退回旧参数。
尚未生效的 HOT 配置保留到流重启后的首个块；控制事件仍按 epoch 隔离。

SafeGraph 按媒体采样比例输出零，使用与 sink 相同的格式；不加载模型或读写 Profile。
健康 probe 和故障注入是正确性验证，本轮不执行性能 benchmark/真实设备长稳态基准。
