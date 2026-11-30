<div align="center">

<a href="https://build-arena.github.io/ConstructionChallenge/">
  <img src="./assets/challenge_title.svg" alt="BuildArena 2.0 — Construction Challenge" width="640" />
</a>

**从机器设计到自主执行。**

[Construction Challenge](https://build-arena.github.io/ConstructionChallenge/) · [BuildArena 1.0](https://build-arena.github.io/) · [English README](../README.md)

</div>

## 欢迎 User 与 Agent

BuildArena 2.0 是一个与 AI Agent 一起建造机器的工程竞技场，基于支持陆地、
海洋与太空机器的物理沙盒游戏 Besiege。它为 AI Agent 在
[Besiege](https://store.steampowered.com/app/346010/_/) 中提供端到端工程工作流：
**自动启动并运行游戏、机器建造、闭环控制、遥测与时间线回放**，并提供
Python 接口和 **MCP 工具**。借助
[BuildArena ToolKit](https://steamcommunity.com/sharedfiles/filedetails/?id=3795335349)
与 Besiege CLI，Agent 可以在仿真中建造机器、运行、观察行为并实施控制。

本项目需要连接**你本机安装的 Steam 正版游戏**，使用其中的方块几何数据、
DLC 内容和 ToolKit 来建造、运行机器。仓库不包含游戏、DLC 或 Workshop MOD。

- **[Construction Challenge](https://build-arena.github.io/ConstructionChallenge/)**：赛道、评分、规则与提交。
- **[BuildArena 1.0 (ICML 2026)](https://build-arena.github.io/)**：原始基准、论文与项目页面。
- **[控制指南](../control/README.md)**：运行命令、控制器、遥测与回放。
- [精细搜索接口与示例](fine-search.zh-CN.md)说明如何声明可调参数、提交 Agent 策略和续跑实验。

## 配置前：先完成前置准备工作

**必须按顺序进行：准备游戏和 MOD → 一键配置并通过验收 → 运行 example 复现。**
案例会在本机游戏中执行真实仿真；仅下载仓库或安装 Python 依赖，不能直接运行案例看效果。

“配置的前置准备工作完成”是指以下条件**全部满足**：

1. 使用 **Windows 10 或 11**、**Linux** 或 **macOS**，安装 Steam 并登录。
2. **拥有 Steam 正版 [Besiege](https://store.steampowered.com/app/346010/_/) 及两个 DLC**：
   [The Splintered Sea](https://store.steampowered.com/app/2165710/Besiege_The_Splintered_Sea/)
   和 [The Broken Beyond](https://store.steampowered.com/app/3639470/Besiege_The_Broken_Beyond/)。
   **游戏本体与两个 DLC 均已安装，Steam 下载和更新全部完成。** 只购买但未安装不算完成；
   水上与太空方块来自这些 DLC。
3. **订阅指定 Workshop MOD [BuildArena ToolKit](https://steamcommunity.com/sharedfiles/filedetails/?id=3795335349)**
   （条目 ID：**3795335349**），并**等待 Steam 下载完成**。只点订阅但未下载不算完成。
   关闭已退役的 Controller、Block Tracker、Collider Dumper、Block Inspector 模组，使用当前 ToolKit。
4. 确认可以从 Steam 正常启动 Besiege。新玩家建议先熟悉进入沙盒、加载机器、开始和停止仿真。

**以上全部完成后，才能进行一键配置。** 一键配置负责本机环境配置与验收，
不会替你购买、安装游戏或 DLC，也不会替你订阅 MOD。

## 一键配置

**只有完成上面的前置准备后**，才能在仓库根目录运行配置。Windows 10 或 11 使用 PowerShell：

```powershell
uv run python scripts/setup.py
```

**尚未安装 [uv](https://docs.astral.sh/uv/)？** 使用包装脚本，它会安装 `uv`、运行 `uv sync`，
并启动同一套配置脚本：

```powershell
powershell -ExecutionPolicy ByPass -File scripts\setup.ps1
```

macOS 或 Linux 在仓库根目录运行：

```bash
uv run python scripts/setup.py
```

Unix 包装脚本会在缺少 `uv` 时安装它，然后运行同一套配置：

```bash
bash scripts/setup.sh
```

脚本会配置本机路径、启用 ToolKit、采集或校验方块数据、生成控制通道目录，
并在游戏中运行全块遥测冒烟测试和火箭入轨返回任务，最后生成 `mcp.json`。
**只有命令成功退出，且 `.local/setup-report.json` 中记录 `status=passed`，
才算“一键配置完成”。** 如果状态为 `blocked` 或 `failed`，请按提示解决问题，
重新运行配置并通过验收后，再运行 example。

### 非默认游戏安装位置

若配置脚本找不到 Besiege，请提供游戏数据目录。Windows 和 Linux 上该目录是 **`Besiege_Data`**：

```powershell
uv run python scripts/setup.py --besiege-data "D:\SteamLibrary\steamapps\common\Besiege\Besiege_Data"
```

Windows 包装脚本传入 `-BesiegeData "D:\SteamLibrary\steamapps\common\Besiege\Besiege_Data"`。
Linux：

```bash
uv run python scripts/setup.py --besiege-data "$HOME/.local/share/Steam/steamapps/common/Besiege/Besiege_Data"
bash scripts/setup.sh --besiege-data "$HOME/.local/share/Steam/steamapps/common/Besiege/Besiege_Data"
```

macOS 的数据根目录是 **`Besiege.app/Contents`**（其中有 `Skins`，没有 `Besiege_Data`）：

```bash
uv run python scripts/setup.py --besiege-data "$HOME/Library/Application Support/Steam/steamapps/common/Besiege/Besiege.app/Contents"
bash scripts/setup.sh --besiege-data "$HOME/Library/Application Support/Steam/steamapps/common/Besiege/Besiege.app/Contents"
```

定位方法：**Steam → Besiege → Manage → Browse local files**。

补齐缺失前提后重新运行配置。脚本会在继续前检查真实产物。

## 四种自动控制案例

**只有[一键配置](#一键配置)通过验收后**（`.local/setup-report.json` 中
`status=passed`），才能在仓库根目录运行以下案例。**每次只运行一个，结束后再运行下一个**。
下面的 PowerShell 是 Windows 写法；macOS 和 Linux 在终端里运行同样的
`uv run python ...` 命令。

```powershell
# 重型火箭入轨、绕行一圈并返回着陆
uv run python control/examples/rocket_orbit_return/run.py
# 变形汽车行驶、起飞、空中特技和着陆续跑
uv run python control/examples/transforming_car_aerobatics/run.py
# 航天飞机轨道飞行、双助推器返回与滑翔回收
uv run python control/examples/shuttle_booster_recovery/run.py
# 星舰第 14 次试飞复刻：热分离、助推器返航、入轨、星链部署与飞船回收
uv run python control/examples/starship_flight14/run.py
```

每个目录只含一份 `machine.json` MCP 建造历史与 Python 启动/控制代码。
每次先从历史重建；航天飞机的限位和刀翼翻转在开始模拟前设置，不改变结构。
生成的 BSG、GUID 绑定和遥测等写入 `datacache/manual_cases/`，不会写进案例目录。
一键配置中的环绕任务也调用相同的 Python 准备和启动逻辑。
汽车脚本会先重新进入场景，清理残留的建造对象，再加载机器；此步骤在可选的 camera 编辑等待之前完成。

任一命令追加 `--edit-before-start --camera-bsg MyCameraMachine`，即可预载后添加 camera，
在游戏中另存为 `MyCameraMachine`，回到终端输入 `yes` 再自动运行。
下次去掉 `--edit-before-start`、保留 `--camera-bsg MyCameraMachine` 即可复用。
同一历史的重建 GUID 稳定，允许重复重建后复用 camera。用游戏镜头和 OBS 等自行录制，
不启用 CLI 屏幕录像或自动跟随。重建时显示 tqdm 进度条，完成后无倒计时或录制提示；控制器结束后留 20 个仿真秒。
可用 `--tail-seconds` 调整，或用 `--prepare-only` 仅离线重建。所有生成文件都保存在 Git 忽略的 `datacache` 内。

## 诊断

```powershell
uv run python -m buildarena.paths
```

该命令会报告已配置与缺失的路径、ToolKit 安装情况以及配置状态。
验证结果见 `.local/setup-report.json`；成功配置会记录
`status=passed`。

## 手动配置（后备）

需要自行配置路径或排查某一阶段时，使用以下步骤。
Inspector 初始化与游戏内验收仍由配置脚本完成。

1. **准备本机与 Steam。** 在 Windows 10 或 11、Linux 或 macOS 上安装上文列出的游戏、两个 DLC 以及 ToolKit
   Workshop 条目。移除或关闭已退役的 Controller、Block
   Tracker、Collider Dumper 和 Block Inspector 模组，确保仅当前 ToolKit
   处于启用状态。
2. **安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，然后**
   在仓库根目录 **准备环境**：

   ```powershell
   uv sync
   Copy-Item .env.example .env
   ```

   仅在 `.env` 尚不存在时复制模板。
3. **在 `.env` 中设置本机路径**，按实际游戏位置调整：

   ```dotenv
   BESIEGE_DATA_PATH=C:\Program Files (x86)\Steam\steamapps\common\Besiege\Besiege_Data
   SAVED_MACHINE_DIR=C:\Program Files (x86)\Steam\steamapps\common\Besiege\Besiege_Data\SavedMachines\BuildArena
   COLLIDER_DUMP_PATH=.local/collider_dump.toml
   ```

   如有需要，请创建 `SavedMachines\BuildArena` 文件夹。相对路径
   以仓库根目录解析；碰撞数据会在下一步生成。
   方块没有 `Skins/Template/<方块名>` OBJ 时仍可放置。Fuel Pump（103）就是这种情况：
   游戏更新有碰撞体，但没有导出皮肤。可贴面和建造描述仍来自碰撞体 dump，
   外形网格用该实心碰撞体，直到对应 OBJ 目录出现。
4. **在 Besiege 的 mod loader 中启用 ToolKit**，然后运行
   `uv run python scripts/setup.py` 以初始化 Inspector、采集产物，
   并验收控制链路。不要再使用已退役的点击方块流程或
   `block_preview.ipynb`。用上面的诊断命令进行验证。
5. **通过 MCP 连接 Agent**，配置见下文。

对于较旧的检出，配置脚本不会迁移遗留的生成配置。
重新运行前请清理过时的配置产物；保留 `datacache/` 以及
`.local/Machine/` 中的机器记录。

## 通过 MCP 连接

配置会生成带有本仓库绝对路径的 **`mcp.json`**。将其导入
Agent 的 MCP 配置，或使用 [`mcp.example.json`](../mcp.example.json)
并替换仓库路径：

```json
{
  "mcpServers": {
    "build-arena": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "C:\\Users\\you\\path\\to\\BuildArena-2-0",
        "python",
        "-m",
        "buildarena.mcp_server"
      ]
    }
  }
}
```

直接使用 CLI 及控制示例，见 [`control/README.md`](../control/README.md)：

```powershell
cd control
uv run python -m besiege_cli --help
```

## 挑战产物与提交

请保留以下三份必需的建造产物：

| 产物 | 用途 |
| --- | --- |
| 原始 `.bsg` 机器 | 可运行的机器。 |
| 有效操作历史 JSON | 产生有效结构更新的操作，用于重建机器。 |
| 全量操作历史 JSON | 完整历史，包含查询以及回滚/错误恢复轨迹。 |

游戏侧产物位于 `SAVED_MACHINE_DIR` 以及 `Besiege_Data/Mods/Data/` 下的
ToolKit 数据目录。建造记录也会保留在 `.local/Machine/`。

**请勿手动修改生成后的机器结构。** 结构改动会使
[Construction Challenge 提交](https://build-arena.github.io/ConstructionChallenge/)
失效。你可以载入、查看、驾驶机器，并调整控制参数。

若要恢复原始机器，从 `.local/Machine/` 还原记录，或从保存的操作历史重建：

```powershell
uv run python scripts/rebuild_from_record.py --record-json ".local/Machine/<machine>/<machine>.json"
```

重建会生成带新时间戳的机器输出。

## 查看机器结构图

在 BuildArena MCP 中调用 `render_machine_structure()`，Agent 会直接收到当前装配体的 1000 × 790 PNG。工具将各方块的外形网格放在建造坐标中，从固定斜视角正交投影。配置好 BuildArena 的方块资源后即可离线使用，无需启动游戏或安装 Blender。

要查看已有候选，可调用 `render_machine_structure(history_json="control/examples/transforming_car_aerobatics/machine.json")`。工具会单独重建这份历史，也可在尚未创建活动机器时调用。输入为以 `start` 开头的有效操作历史 JSON，路径可以是绝对路径或相对仓库根目录的路径。更新后重启已有的 BuildArena MCP 服务，即可在 `query` 工具组中发现新工具。

要将同一视图保存为文件，在仓库根目录运行：

```powershell
uv run python -m buildarena.rendering.structure control/examples/transforming_car_aerobatics/machine.json --output .local/car-structure.png
```

省略 `--output` 时会在输入文件旁生成 `<历史文件名去掉扩展名>.structure.png`。

### 查看仿真轨迹中的一帧

Agent 可以把试验结果中 `metrics.trajectory_file` 的实际路径传给 `render_trajectory_frame`。例如，要看估算落地时机器各方块的位置，可传入 `time_s=metrics.landing[0]`。工具会从记录范围内选时间最近的一帧。也可以传入精确的 `sample_sequence`，两种选择方式只用一种。

```python
render_trajectory_frame(trajectory_csv="experiment/trial-00001/simulation/telemetry.csv", time_s=0.76)
```

默认使用 CSV 旁的 `machine_prepared.bsg`，也可通过 `machine_bsg` 指定与轨迹 GUID 匹配的存档。批量试验使用候选自己的运行目录。每张图自动取景，标出实际帧号、仿真时间和有姿态记录的方块数。缺少姿态的方块会省略；柔性连接件使用初始外形，图像只能反映逐块的位置和朝向。

```powershell
uv run python -m buildarena.rendering.trajectory experiment/trial-00001/simulation/telemetry.csv --sample-sequence 37 --output .local/frame-37.png
```

## 按方块和物理量读取遥测

在新版运行目录的 `telemetry.csv` 中，`block_guid` 标识实例，`block_name` 是建造工具使用的标准方块名，`block_type_id` 是游戏方块类型编号。同型方块共享名称、各有 GUID。已有 CSV 也可以解析：将对应的 `*_prepared.bsg` 放在 CSV 旁，或传 `machine_bsg` 指定路径。

MCP 工具 `extract_telemetry_tracks` 接受一份“跟踪对象 → 物理量列表”。对象可以是标准名称，也可以是具体 GUID。批量试验传候选自己的 `metrics.trajectory_file`。下例用起始方块代表整机。

```python
extract_telemetry_tracks(
    trajectory_csv=metrics["trajectory_file"],
    tracks={"Starting Block": ["position", "direction"],
            "Boulder": ["position"],
            "Wheel": ["angular_velocity"],
            "Spinning Block": ["angular_velocity"]},
)
```

| 物理量 | 含义 |
| --- | --- |
| `position`、`velocity` | 方块原点的 XYZ 坐标、记录的线速度。批量拆分后，坐标已减去该机器的工位偏移。石头坐标覆盖整段记录，计分时使用的碰撞球心见评分器。 |
| `direction`、`rotation` | 方块本地 +Z 轴在世界坐标中的单位方向、原始四元数 `[x,y,z,w]`。 |
| `angular_velocity` | 该方块的遥测角速度向量 `[avx,avy,avz]`。判断是否发出了驱动指令需要另看控制记录。 |
| 数值列名 | 例如 `health`、`vx`。缺少有效值返回 `null`。 |

工具按实例返回首末样本、采样数、各物理量有效数、可用名称和未匹配目标。完整结果写到候选目录中的 `telemetry.tracks-*.json`，路径在 `tracks_file`。每个实例的 `samples` 行依次包含帧号、仿真秒数和 `quantities` 中各项的值。缺帧保留原始帧号；当某实例在 BSG 中存在但没有上报时，样本数为零。

要让每次仿真自动提取，给 `besiege_cli run` 或 `buildarena.search` 追加 `--track-spec <JSON 文件路径>`。JSON 内容与上例的 `tracks` 相同，可直接使用[示例配置](../control/examples/telemetry-tracks.json)。一次搜索传一次配置即可；分多次命令续跑时继续传同一参数，或设置环境变量 `BUILDARENA_TRACK_SPEC`。每个运行目录的 `summary.json` 和搜索试验的 `metrics.telemetry_tracks` 均含提取摘要。批量成员可使用不同配置。

也可以离线读取已经录好的数据：

```powershell
uv run python -m buildarena.telemetry_tracks experiment/trial-00001/simulation/telemetry.csv --track-spec control/examples/telemetry-tracks.json
```

## 渲染建造历史动画

以有效操作历史 JSON 为唯一必需输入，自动生成连续环绕的搭建动画、去除背景鬼影帧、同步步骤字幕，并验证 MP4：

```powershell
uv run --extra render python scripts/render_history.py control/examples/rocket_orbit_return/machine.json
```

默认 1080p、30 fps，支持中断续跑。请使用 **Blender 5.1.1** 和 **BesiegeCreationImporter 源码提交 `c2c2b8b5d1171c03aee05c2f888c394aa3775345`**，并配置好游戏资源。

**本仓库不包含 Blender、导入器源码或游戏素材。** Blender 需单独安装；导入器在首次渲染时自动下载到 Git 忽略的 `.local/` 缓存。详见[固定版本、安装及离线配置说明](rendering.md)。
