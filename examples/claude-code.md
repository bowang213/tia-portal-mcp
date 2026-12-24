# Claude Code 配置示例

在 Windows 机器上装好博途并 `pip install "tia-portal-mcp[windows]"` 后：

```powershell
claude mcp add tia-portal -- tia-portal-mcp
```

或把下面这段写进项目根目录的 `.mcp.json`：

```json
{
  "mcpServers": {
    "tia-portal": {
      "command": "tia-portal-mcp",
      "args": [],
      "env": { "TIA_MCP_BACKEND": "auto" }
    }
  }
}
```

没有博途的机器上先用 mock 练手：`"args": ["--mock"]`，
整个建块 → 编译 → 仿真流程都能跑通。

推荐给 agent 的开场白：

> 先 tia_status 看后端和项目状态；改块之前用 tia_plan 预览；
> 编译只看 errors；仿真验证通过之前不要提下载到真 PLC。
