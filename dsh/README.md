# Lantern DSH 插件

这个目录是一个可链接到 DeepSeek Harness 的本地 bundle。它把 Lantern 暴露为 `lantern_project` 工具，并通过 DSH 的 `ctx.llm.stream()` 调用当前 Agent 已选中的模型。

## 安装到 DSH

在 DSH 的插件管理器中安装本地目录 `D:\探索\dsh`。如果使用 profile 文件，加入一个 `file:` 依赖并启用 bundle。安装或配置生效后重启 DSH，或者在启用 HMR 的 profile 中重新加载 bundle。

如果只想在本地 profile 做一次验证，可以直接使用仓库附带的 `profile.patch.yml`，例如 `dsh --profile web --patch D:\探索\dsh\profile.patch.yml`。这个 patch 直接挂载本地插件文件，适合先验证工具和实时模型调用，再决定是否安装 bundle。

`cordis.patch.yml` 默认把 Lantern 根目录写成 `D:\探索`。复制仓库到其他位置时，将 `root` 改为仓库根目录。`python` 可改成 Python 可执行文件的绝对路径，例如 `D:\Python312\python.exe`。

## 在 DSH 中调用

让 Agent 调用 `lantern_project`，传入主题、目标轴、证据文档和可选事实。下面的输入会让 Lantern 用当前 DSH 模型读取证据并返回带证据链的结果。

```json
{
  "subject": "release-status",
  "goals": ["status"],
  "axes": [
    {"key": "status", "question": "what is the release status"}
  ],
  "documents": {
    "release-note": "The release status is ready."
  }
}
```

插件会从当前 Agent 的 `agent.model.current()` 读取 `provider`、`model` 和可选的 `reasoningEffort`。没有当前选择时，可以在 bundle 配置中提供 `provider` 和 `model`。模型只负责 `observe` 和 `propose` 的结构化输出，规则派生、证据校验、结果状态和 bundle 记录由 Lantern 本地代码完成。

## 当前边界

此版本提供 DSH 的实时模型桥接和一个可直接验证的工具。JSON 工具参数不承载可执行 Python `Rule`。需要动态规则时，先在宿主侧注册安全模块，再通过 Python `ProjectionPlugin(modules=...)` 或后续 DSH 模块适配层接入。插件子进程使用 DSH 的 `subprocess` 服务，遵守 DSH 的取消和清理生命周期。
