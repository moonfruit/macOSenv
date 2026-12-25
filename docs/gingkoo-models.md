# 查看 Gingkoo 当前会话的模型

在 T3 Code 的会话页打开 **项目脚本 → 当前模型**。内置终端每隔两秒检查一次当前线程，只有结果改变才会输出新行。按 `Ctrl+C` 停止。这个入口保存在本机 T3 的默认项目脚本中，另行设置了脚本列表的项目可直接使用下面的命令。

```console
$ gingkoo-models
第 1 轮 · Gingkoo · dev-max → gpt-6.3-astra  [completed]
```

左边是本轮请求的网关别名，右边是响应报告的模型 ID。这个结果只适用于这次回复。网关可能改写 ID，也可能在下一轮切换上游。如果只返回原别名，脚本会提示上游未知。

## 在会话中使用

- 在 T3 的内置终端运行 `gingkoo-models` 查看本轮，或运行 `gingkoo-models --watch` 持续观察。
- 也可以让 Claude Code 在会话里执行 `gingkoo-models --json`，查看 `requested` 和 `reported`。脚本本身不调用网关。通过聊天让代理执行时，聊天请求仍照常计费。
- 在外部终端运行 `gingkoo-models --thread <T3 线程 ID>`，或用 `gingkoo-models --session <Claude 会话 UUID>` 查看指定 Claude 主会话的最近回复。独立 Claude 会话没有 T3 的请求别名。

## 如何判断

脚本用 `T3CODE_THREAD_ID` 定位当前线程，只读本机 T3 的 `userdata/statev2.sqlite`，取最新一轮当前尝试的主代理记录。运行中的 Claude 如已写出本轮响应，则读取对应会话的 JSONL 中的 `message.model`。脚本忽略子代理、合成消息和 API 错误，不会拿上一轮的响应补齐本轮。尚无结果时可以保持观察，等本轮结束后再看。

脚本不读取 API Key，不保存对话或模型缓存。它依赖 T3 和 Claude Code 的本地记录格式，升级后如果无法读取，先核对这两处格式及 `T3CODE_HOME`、`CLAUDE_CONFIG_DIR`。
