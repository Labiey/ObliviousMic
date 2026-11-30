# Profile/Asset v1 (P4)

默认数据根 `./data`。档案记录保存在 `profiles/<uuid>/profile.json`，
私有模型在 `modules/<module_id>/resources/private/<digest>/` 下按 SHA-256 保存。
公开模型位于模块的 `resources/public/<digest>/` 或共享空间 `assets/sha256/<digest>/`。
读取模型时核对摘要和归属。NumPy 使用 `allow_pickle=False`。

Manifest 包含 kind/module/version/format_version/source_model_id/hash/created_at/profile_id/
compatibility/preprocessing_version/private。公开 ONNX 导入需要指定 SHA256、license/source，拒绝
带 enrollment initializer 或外部 data 的模型。私有 BSRNN 验证 enroll_mag 形状和 12 个显式状态。

ProfileStore 创建和读取 ObliviousMic 的 `profile_schema=1` 档案。`add_artifact` 验证 embedding dtype、
归一化和私有 core ABI，按摘要复制并原子发布元数据。私有清单的 `storage_path` 记录相对数据根的受管理路径。

GraphStore 在 `graphs/<uuid>/preview.json` 中保存草稿、设备绑定、线路和配置版本。
节点通过 `preset_id` 引用 `modules/<module_id>/presets/` 中的参数表，表使用 `table_schema=2`，
凭据保存在表的 `private_settings`。各图的 `state/main.json` 保存已应用主图及实时参数。
`state/active_graph.json` 指向当前图。`state/preferences.json` 保存语言、撤销步数、设备列表显示和搜索分页设置。

配置保存检查 `expected_revision`，写入当前图时同时核对 `X-Workspace-Id`。冲突返回 409。
切换前拒绝运行设备、queued/running 任务及未结束图事务。候选运行时恢复后最后提交选择指针，
指针失败保留原运行时。所有档案及默认工作区的 LKG 依赖均阻止相应模块版本卸载。

ResourcePool 按 artifact hash/backend/device/shape&runtime options 共享可信显式状态模型 session；
参考计数、显式 lease release、预算和可回收 unused cache 有界。原生加载不持有 telemetry 元数据锁。
共享 run 串行化，返回数组在锁内复制，防止 OpenVINO infer-request view 被另一实例覆盖。
滑窗/ring/recurrent/OLA 状态始终属于模块实例。模型大小×4 是可配置预算的预约估计，不代表实测 RSS/VRAM。

测试覆盖原生 private core／embedding 的复制和 hash 验证、无效向量拒绝、原输入保留、
独立配置／LKG 恢复、版本冲突与切换故障注入，以及资源预算。

0.2.0 新增声明式资源角色绑定，见 [模块分发](MODULE_DISTRIBUTION_V1.md)。资源先经过完整 hash 验证后，
就绪查询对路径／大小／mtime 未变的文件复用内存结果；实际运行与档案读取仍完整验证 hash。
普通初始化自动补全档案和资源参数，本地模板导入计算摘要并明确记为用户提供、再分发权利未确认。


公共模型资源可显式声明 format=onnx/binary/json/text，省略仍按 ONNX 校验。
非 ONNX 数据不会自动执行；binary 用于由模块后端读取的原始权重，JSON/文本先验证编码和内容，最多 16 MiB。
每个资产按 SHA-256 寻址。元数据的 `storage_file` 必须使用 `model.onnx`、`asset.bin`、`asset.json` 或 `asset.txt`。
自动下载单资源最多 2 GiB，须声明精确大小、摘要和已核实许可；磁盘不足时在下载前失败。
这不放宽代码 ZIP、主题 ZIP 或普通音频上传上限。
