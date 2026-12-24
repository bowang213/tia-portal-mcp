# tia-portal-mcp

**不用截图、不用 Computer Use，让 AI 像真人工程师一样操作西门子博途（TIA Portal）——而且省 token。**

一个跑在 Windows 上的 MCP server：优先走博途官方 Openness API 做结构化操作（开项目、建/改 SCL 块、编译、保存），Openness 够不着的界面（对话框、PLCSIM 面板）走语义化 UI Automation——读的是控件树（角色+名字+状态），不是像素；而且只回传**变化的部分（delta）**。默认目标永远是仿真，下载到真 PLC、删块这类危险操作需要显式确认。

实测对比（`scripts/benchmark_tokens.py`，任务：开项目→建电机 FB→编译→启动仿真→验证自锁）：

| 路线 | token 消耗 |
|---|---|
| 截图 Computer Use（12 步 × 约 2000/步，估算） | 约 24,000 |
| 本项目（实测 9 次结构化调用的响应） | **228** |

约 **105 倍**差距（只计响应载荷，不含工具定义与请求）。而且每一步都是可验证的结构化调用，不是猜像素坐标。

## 为什么不用截图 Computer Use

- **贵**：一张 1920×1080 截图进视觉模型约 1500–2500 token，博途里点一个向导就是十几步。
- **脆**：分辨率、缩放、主题、弹窗位置一变，坐标就失效；博途界面密度极高，图标又小又像。
- **不可验证**：截图里"看起来编译成功了"和编译器返回的 `error_count: 0` 是两回事。
- **不像工程师**：真人工程师改程序是改 SCL 源码、看编译报错、开仿真强制输入看输出——本项目把这条工作流原样做成工具。

## 架构

```mermaid
flowchart LR
    Agent["AI Agent<br/>(Claude Code / 任意 MCP 客户端)"] -->|MCP stdio| Server["tia-portal-mcp<br/>紧凑响应层"]
    Server --> Service["Service 层<br/>安全门 · 审计日志 · batch/plan"]
    Service --> Mock["MockBackend<br/>内存项目 + PLCSIM 风格仿真<br/>任何平台可跑"]
    Service --> Openness["OpennessBackend (Windows)<br/>pythonnet → Siemens.Engineering.dll"]
    Service --> UIA["UIA 兜底 (Windows)<br/>语义控件树 + delta 快照"]
    Openness --> TIA["博途 TIA Portal V17–V20"]
    UIA --> TIA
    Mock --> Sim["电机启停自锁扫描周期"]
```

三条路线按优先级：**Openness API（结构化）> 语义 UIA（控件树 delta）> 截图（永不使用）**。

## 快速开始

### 1 分钟跑通 mock（不需要博途，任何系统）

```bash
git clone https://github.com/bowang213/tia-portal-mcp && cd tia-portal-mcp
python examples/demo_mock.py     # 建块→编译→仿真→自锁验证，全流程
pip install pytest && python -m pytest   # 56 个测试
python scripts/benchmark_tokens.py
```

### 接到 MCP 客户端

```bash
pip install .                    # 含官方 mcp SDK（1.x/2.x 均可）
tia-portal-mcp --mock            # mock 模式
```

客户端配置见 `examples/mcp-client.json` 和 `examples/claude-code.md`。

### Windows + 真博途

1. 安装 TIA Portal V17–V20，勾选 **Openness** 选项。
2. 把当前 Windows 用户加入 **"Siemens TIA Openness"** 用户组（安装后需重新登录）。
3. `pip install ".[windows]"`（pythonnet + pywinauto + comtypes）。
4. 直接 `tia-portal-mcp` 启动（`TIA_MCP_BACKEND=auto` 会自动探测
   `C:\Program Files\Siemens\Automation\Portal Vxx`；探测不到时用环境变量
   `TIA_PORTAL_PATH` 指向含 `Siemens.Engineering.dll` 的 PublicAPI 目录）。
5. 首次连接时博途会弹 Openness 白名单/安全确认框，在界面里点一次允许即可——
   就像真人第一次授权一样。之后它会优先**附着到你已经打开的博途**，没有才新开带界面的实例，你能全程看着它操作。

## 工具一览（20 个）

| 工具 | 作用 | 省 token 设计 |
|---|---|---|
| `tia_status` | 后端/博途/项目/仿真状态 | 一行摘要 |
| `tia_open_project` / `tia_close_project` / `tia_save_project` | 项目开关存 | — |
| `tia_project_tree` | 项目树 | 深度限制 + 折叠计数 |
| `tia_list_blocks` | 块列表 | 分页 + 内容 hash |
| `tia_get_block` | 读块源码 | 传 `if_hash` 未变不重发；大块默认截断分页（`offset`/`max_chars`） |
| `tia_create_block` / `tia_update_block` | 建/改 OB·FB·FC·DB（SCL） | 只回 hash |
| `tia_delete_block` | 删块 | **需 `confirm=true`** |
| `tia_compile` | 编译 | **只回 errors/warnings**，不回完整日志 |
| `sim_start` / `sim_stop` | 启停仿真 | 默认目标即仿真 |
| `sim_read_tags` / `sim_write_tags` | 读写仿真变量 | 禁止强制输出点 |
| `sim_scan` | 跑 N 个扫描周期 | 一次回全部变量 |
| `uia_snapshot` | 语义控件树 | 首次全量，之后**只回 delta** |
| `uia_act` | 按语义 id 操作控件 | 不用坐标 |
| `tia_batch` | 一次调用跑多步 | 一轮对话多步操作 |
| `tia_plan` | 干跑预览计划 | 标出变更步与需确认步 |

## 省 token 的具体设计

- **摘要优先**：状态、编译结果先给结论，细节按需取。
- **编译只回报错**：完整构建日志可能几千 token，`errors/warnings` 通常个位数。
- **hash 跳过未变内容**：`tia_get_block(if_hash=...)` 未变只回 `{"unchanged": true}`。
- **分页 + 深度限制**：大项目树/块列表不会一次灌爆上下文。
- **delta 快照**：UI 第一次给紧凑控件树，之后只给新增/删除/变化的节点（典型一步几十 token）。
- **batch / plan**：多步操作一次往返；执行前可干跑预览，省掉试错轮次。

## 安全模型

- **仿真优先**：默认目标是仿真；本版本甚至不提供下载到真 PLC 的工具。
- **危险操作确认门**：删块必须 `confirm=true`，`tia_plan` 会提前标出来。
- **禁止强制输出**：仿真只能写输入点，输出由扫描周期驱动，和真机调试习惯一致。
- **审计日志**：所有变更操作追加写入 JSONL（默认 `~/.tia-portal-mcp/audit.jsonl`，
  可用 `TIA_MCP_AUDIT_LOG` 改路径），事后可查 agent 动过什么。

## 诚实状态（v0.1.1）

- ✅ **MockBackend 完整可用并有测试覆盖**：内存项目、SCL 结构检查编译
  （缺 `END_FUNCTION_BLOCK`、BEGIN/END 不配平、漏分号等）、PLCSIM 风格扫描周期
  （电机启停自锁）、delta 快照、紧凑响应、安全门、batch/plan、审计日志。
  56 个测试在 Linux 上全绿，CI 覆盖 Ubuntu + Windows。
- ⚠️ **OpennessBackend 是骨架，已实现**：安装探测（V17–V20）、DLL 加载、
  附着/启动博途、开/存/关项目、枚举设备与块、导出块为 SCL、`ICompilable` 编译
  及报错映射。**需要在真实 Windows + 博途机器上验证**：各版本 Openness API
  形状略有差异；块导入（外部源生成块）目前明确抛错说明，未冒充可用。
- ⚠️ **真 PLCSIM 变量读写未接**（路线图：PLCSIM Advanced Simulation Runtime API）；
  现阶段仿真走 mock，或在博途界面里开 PLCSIM 后用 `uia_snapshot/uia_act` 操作。
- ⚠️ UIA 兜底已实现（pywinauto UIA 后端），delta 逻辑纯 Python 有测试；
  真机控件树形状需在博途上实测调优。

## 路线图

- [ ] 在博途 V19/V20 真机验证 Openness 块导入/导出与编译报错映射
- [ ] PLCSIM Advanced API：真仿真变量读写与扫描控制
- [ ] PLC 变量表 / 数据类型（UDT）读写
- [ ] LAD/FBD 块的 XML 导入导出
- [ ] 下载到真 PLC（带双重确认 + 下载前自动备份项目）
- [ ] HMI 画面变量绑定检查

## License

MIT

---

## English summary

**tia-portal-mcp** is an MCP server that lets an AI agent operate Siemens
TIA Portal （博途） like a human engineer — without screenshot-based Computer
Use. It prefers the official Openness API (structured project/block/compile
operations via pythonnet on Windows), falls back to semantic UI Automation
(accessibility tree with **delta snapshots**, never pixels), and defaults to
simulation with confirmation gates on destructive actions and a JSONL audit
log. A fully working mock backend (in-memory project, SCL structural compile
checks, PLCSIM-style scan cycle with motor seal-in logic) runs anywhere and
is covered by 56 tests; the measured token cost of a representative task is
~228 tokens (responses only) vs. ~24,000 estimated for a screenshot route
(~105x less). The
Openness backend is a skeleton that needs verification on a real Windows +
TIA Portal machine; block import and real PLCSIM tag access are explicitly
not yet wired up. See the Chinese section above for details.
