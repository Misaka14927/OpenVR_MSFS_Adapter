# OpenVR MSFS Adapter

把 **SteamVR / Pico Connect 的 Pico 4 手柄**映射到 **Microsoft Flight Simulator 2024** 的飞行控制适配器。它通过 OpenVR 读取手柄位姿，通过 SimConnect 驱动 MSFS，适合只用 VR 手柄、没有实体驾驶盘/油门台的玩家。

当前重点适配 **Asobo Boeing 737 MAX 8**，同时提供参考 [VAU320](https://github.com/vrcau/VAU320) 的 **空客 Sidestick 模式**。

> **VAU320 是什么？** VAU320 是 **VRChat 中的一个 A320neo 客机机模**（VRChat 航空模拟项目）。玩家可以在 VRChat 中进入 A320neo 驾驶舱，像操作真实客机一样使用 VR 手柄控制 Sidestick、油门和反推。本项目的“空客模式”参考了 VAU320 在 VRChat 中的 VR 手柄操作逻辑（左手 Grip 旋转控制 Sidestick 的 Roll/Pitch、手掌横移控制 Rudder，右手控制油门与反推）。
>
> VAU320 项目地址：<https://github.com/vrcau/VAU320>

> 本工具是面向模拟飞行的辅助映射器，不适用于真实飞行。请避免在在线联机中造成误操作；使用风险自担。

## 演示视频

Bilibili：[【MSFS2024 VR飞行插件】](https://www.bilibili.com/video/BV1Bh2AzrE7T)

## 交付内容

| 内容 | 位置 |
| --- | --- |
| 可执行文件 | `dist\OpenVR_MSFS_Adapter.exe` |
| 源码 | 本目录（`main.py`、`ovrmsfs\`、`tests\`） |
| 配置 | 程序同目录的 `config.json`（首次运行自动生成） |
| 日志 | 程序同目录的 `OpenVR_MSFS_Adapter.log` |
| 许可 | `LICENSE`、`THIRD_PARTY_NOTICES.md`、`licenses\` |
| 构建脚本 | `build.ps1`、`requirements.txt` |

> GitHub 仓库只包含源码、文档与测试；`dist/`（含已构建 exe）、`config.json` 和日志按 `.gitignore` 不随仓库提交。克隆后请在仓库根目录运行 `build.ps1` 生成可执行文件，或使用本地发布包。

已测试环境：Windows 11、Pico 4 + Pico Connect + SteamVR、MSFS 2024 `1.9.37.0`（SU7.4）、默认 737 MAX 8。尚未验证其他头显、其他 Pico 驱动版本及其他机模。

## 快速开始

1. 启动 Pico Connect 和 SteamVR，唤醒并确认左右手手柄都被追踪。
2. 启动 MSFS 2024，加载 737 MAX 8 飞行（必须进入飞行后 SimConnect 才稳定提供数据）。
3. 运行 `dist\OpenVR_MSFS_Adapter.exe`。默认会按配置自动开始；窗口顶部会显示 SteamVR/SimConnect/适配器的连接状态。
4. 戴好头显，在 MSFS 中进入 VR，开始飞行。

程序通常在打开后 1–5 秒内自动连接；如果 SimConnect 连接失败，可先确认已加载飞行，再在窗口中点击“停止适配器”→“开始适配器”。无需重启程序。

## 控制模式

在 GUI 的 **“控制模式”** 页选择模式，然后点击右上角 **“保存并应用”**。配置会立即生效（无需退出游戏或重启适配器）。

### 波音模式（默认，`boeing`）

保留当前的操作习惯：

| 输入 | 功能 |
| --- | --- |
| 左手 Grip + 手柄上下移动（默认“左半圆”） | Yoke 滚转：上移到底 = 右滚到底，下移到底 = 左滚到底；水平分量忽略 |
| 左手 Grip + 向右/左平移（可选“水平平移”） | 旧版 Yoke 滚转：右移 = 右滚，左移 = 左滚 |
| 左手 Grip + 手柄向后拉 | Yoke 俯仰 = 抬机头；松手自动回中 |
| 右手 Grip + 手前/后平移 | 双发油门；松手保持最后位置 |
| 右手 Trigger 按住并后拉 | Reverse（需油门怠速；见下文） |
| 右手 Trigger 双击 | TOGA |
| 右手 Trigger 三击 | A/T Disconnect |
| 可选 Rudder 摇杆轴 | 在 GUI“控制模式”页选择；默认关闭 |

**波音 Yoke 的左半圆抽象**：默认 `yoke.roll_axis = "vertical"`。把左侧空间想象成半个圆，左手在抓取点上方/下方移动，等效于沿半圆到顶端/底端，分别给出满右滚/满左滚；此时只使用手柄的垂直位移，横向位移不会影响滚转。`yoke.roll_axis` 可在 GUI 改回 `"horizontal"` 使用旧版左右平移，并分别调节滚转与俯仰的满偏转行程（`yoke.roll_travel_m` 默认 0.12 m，`yoke.travel_m` 用于俯仰，默认 0.18 m）。若方向相反，使用 `yoke.invert_roll`/`invert_pitch`。

**波音模式 Rudder 轴**可选：

- `off`：适配器不发送 Rudder，完全沿用 MSFS 原有输入（当前配置里左摇杆 X = Rudder）。
- `left_stick_x`、`left_stick_y`、`right_stick_x`、`right_stick_y`：适配器读取对应手柄摇杆，发送 `AXIS_RUDDER_SET`。

注意：若选择某个摇杆轴，MSFS 原生输入配置中不要再把同一轴绑定到 Rudder，否则会双重输入。例如当前已修改的 MSFS Meta Quest 默认配置中左摇杆 X 原本是 Rudder；选 `left_stick_x` 时可不改它（两个输入同向叠加一般可接受），但选其他轴时建议取消原生左摇杆 X 的 Rudder 映射。

### 空客模式（`airbus`，参考 [VAU320](https://github.com/vrcau/VAU320)）

使用 **左手** 模拟 Airbus Sidestick，右手负责油门：

| 输入 | 功能 |
| --- | --- |
| 左手 Grip + 手腕前后旋转 | Sidestick 俯仰（Pitch） |
| 左手 Grip + 手腕左右旋转 | Sidestick 横滚（Roll） |
| 左手 Grip + 手掌横向平移 | Rudder（VAU320 风格，带旋转中心补偿） |
| 松手 | 按 `airbus.auto_center` / `rudder_auto_center` 回中 |
| 右手 Grip / Trigger | 与波音模式相同（油门、Reverse、TOGA、A/T） |

空客模式以 **抓取瞬间的手柄姿态为零点**，用之后相对抓取姿态的旋转来产生 Roll/Pitch。默认旋转参考系为 `"world"`（VAU320 / SaccFlight 风格的房间/前向参考系）；如果握手柄的自然角度与你希望的手腕轴向不一致，可在 GUI 改切 `"controller"`（手柄抓取姿态参考系）。旋转量按 `max_roll_deg`/`max_pitch_deg` 归一化，超过最大角度后饱和。

**Rudder 与旋转的动作分离：**

- OpenVR 报告的 Pico 手柄姿态原点并不是握手/手腕旋转中心；只旋转手柄时，姿态位置会画出一个圆弧，从而看起来像横向平移。本项目默认加入手柄局部坐标的旋转中心偏移（`airbus.rudder_pivot_x_m/y_m/z_m`，默认按 Pico 实测约 `0 / 3.8 / 10.8 cm`），用 `位置 + R(姿态) × 偏移` 作为 Rudder 参考点，补偿这部分旋转带来的位移。位置偏移和默认值来自本机实测；更换握法或手柄时可在 GUI 微调；将三项设为 0 可关闭补偿。
- 另有 `rudder_ignore_rotation`（默认开）：检测到手腕旋转超过 `rudder_rotation_threshold_dps`（默认 15°/s）时，开始一段保持时间（`rudder_rotation_hold_ms`，默认 150 ms），期间小于 `rudder_rotation_slip_m`（默认 2 cm）的横向漂移会被忽略；超过死区的横向平移仍可驱动 Rudder。通过旋转中心补偿后，旋转本身不应再明显推动 Rudder。
- 若仍出现“旋转带动 Rudder”，优先微调三个偏移，或适当增大横移死区；把 `rudder_ignore_rotation` 设为 false 可完全关闭该抑制逻辑。
- 方向与预期相反时，可在“空客模式”页勾选 `反转俯仰`、`反转滚转`、`反转 Rudder`。
- 空客模式不使用“左手 Yoke（波音）”页的行程参数；请使用“空客模式”页的旋转/Rudder 参数。
- 目前空客模式的 Sidestick 固定为左手；右手保持油门与手势功能。
- 切换到空客模式前，请确认 MSFS 中 `AXIS_RUDDER_SET` 没有被其他输入同时占用（尤其此前给 Pico 左摇杆配置的 Rudder 绑定）。

> 2026-12 实测确认：空客模式下 Roll/Pitch 正常；加入旋转中心补偿后，绕手柄中心/手腕旋转不会再带动 Rudder，而横向平移手掌仍能控制 Rudder；波音左半圆模式下上移 = 右滚、下移 = 左滚，左滚较旧版平移模式明显改善。

## 手势 / Trigger

右手 Trigger 同时用于 VR 点击，因此短按手势会与游戏原生点击同时发生。默认规则：

- **双击**（多击窗口内 2 次短按）→ `TOGA`（默认发送 `AUTO_THROTTLE_TO_GA`）
- **三击** → `A/T Disconnect`（默认发送 `AUTO_THROTTLE_DISCONNECT`）
- **Reverse**：右手 Trigger 按住，同时手柄相对抓取点向后拉超过 `reverse_pull_m`；默认不要求长按（`reverse_long_press_ms = 0`），松开 Trigger 退出。
- Reverse 默认有 **油门怠速互锁**（`reverse_require_idle = true`，`reverse_idle_max_pct = 5%`）：只有油门在慢车附近才允许进入反向推力，避免在起飞推力下误触发。可在 GUI 关闭或改阈值。
- 需要先取消长按等待时，把“最短按住时间”设为 0；要只在长按后触发反向，可把它设为 600、700 ms 等。
- Reverse 默认模式 `axis`：向两发发送负油门轴值；实测中 737 MAX 在油门慢车时按住 Trigger 后拉可进入反推并保持，松开恢复。
- 双击/三击的短按上限为 280 ms，多击窗口 380 ms；可在 GUI 调整。

## GUI 页面说明

- **状态**：左右手柄状态（连接/追踪/按键/位置）、SimConnect、自动油门 ARM/A/T 状态、Yoke/Sidestick 与 Rudder 实时数值、油门条、手势计数、最近动作、日志摘要。
- **控制模式**：波音/空客模式、波音模式 Rudder 轴、反转与死区等。
- **左手 Yoke（波音）**：滚转输入（左半圆/水平）、滚转与俯仰各自的满偏转行程、死区、灵敏度、平滑、自动回中、反向。
- **空客模式**：左列 Sidestick（最大角度、死区、灵敏度、平滑、反向、自动回中、旋转参考系）；右列 Rudder（行程、死区、灵敏度、平滑、反向、自动回中、旋转时忽略漂移/死区/阈值/保持时间、旋转中心偏移 X/Y/Z）。
- **右手油门**：抓取按键、行程、死区、灵敏度、平滑、最小/最大百分比、方向反转、抓取时是否读取当前油门。
- **手势 / Trigger**：快捷键、多击窗口、动作选择、Reverse 长按/后拉/怠速/模式/百分比。
- **常规**：自动启动、轮询频率、前向偏航偏移（用于 HMD/房间方向与默认 -Z 不一致时）。
- **SimConnect**：可修改所有 SimConnect 事件名；默认包含 `AXIS_AILERONS_SET`、`AXIS_ELEVATOR_SET`、`AXIS_RUDDER_SET`、`AXIS_THROTTLE1_SET`、`AXIS_THROTTLE2_SET`、`AUTO_THROTTLE_TO_GA`、`AUTO_THROTTLE_DISCONNECT`、`THROTTLE_REVERSE_THRUST`。
- **日志**：实时日志，可清空显示；同时写入程序目录日志文件。

“保存并应用”会写入 `config.json` 并立即重建映射；“重新加载”读取磁盘配置；“恢复默认”只填入界面，需再点击保存。出现配置错误时会弹窗。

## 油门事件的重要说明

MSFS 的 `AXIS_THROTTLEx_SET` 是**双极轴**，不是 `THROTTLEx_SET` 的 0–16383 单极轴：

- `-16383` = 慢车
- `0` = 控制范围中点
- `+16383` = 向前最大
- 低于 `-16383` 可用于反向推力范围（实际可用下限取决于飞机）

本项目已经按这个语义换算。如果看到油门总是停在约 45.8%，通常是使用了旧版本，或油门的 `throttle1_event/throttle2_event` 被手动改成了仍按 0–16383 表示的普通事件。若改成 `THROTTLE1_SET`/`THROTTLE2_SET`，请另配换算；默认推荐保持 `AXIS_THROTTLE1_SET`/`AXIS_THROTTLE2_SET`。

## 配置参考（关键字段）

完整默认值见 `ovrmsfs/config.py` 与程序的 `config.json`。主要字段：

```json
{
  "control": { "mode": "boeing" },
  "boeing_rudder": {
    "source": "off",
    "invert": false,
    "deadzone": 0.02,
    "sensitivity": 1.0,
    "smoothing_ms": 25.0
  },
  "airbus": {
    "max_pitch_deg": 30.0,
    "max_roll_deg": 30.0,
    "deadzone_deg": 1.5,
    "sensitivity": 1.0,
    "smoothing_ms": 25.0,
    "invert_pitch": true,
    "invert_roll": true,
    "auto_center": true,
    "return_ms": 250.0,
    "rotation_frame": "world",
    "rudder_enabled": true,
    "rudder_travel_m": 0.10,
    "rudder_deadzone_m": 0.003,
    "rudder_sensitivity": 1.0,
    "rudder_smoothing_ms": 25.0,
    "rudder_invert": false,
    "rudder_auto_center": true,
    "rudder_return_ms": 250.0,
    "rudder_ignore_rotation": true,
    "rudder_rotation_slip_m": 0.02,
    "rudder_rotation_threshold_dps": 15.0,
    "rudder_rotation_hold_ms": 150.0,
    "rudder_pivot_x_m": 0.0,
    "rudder_pivot_y_m": 0.038,
    "rudder_pivot_z_m": 0.108
  },
  "yoke": {
    "roll_axis": "vertical",
    "roll_travel_m": 0.12,
    "travel_m": 0.18,
    "invert_roll": true,
    "invert_pitch": true,
    "auto_center": true
  },
  "throttle": { "invert": false, "min_pct": 0.0, "max_pct": 100.0 },
  "gestures": {
    "reverse_long_press_ms": 0.0,
    "reverse_pull_m": 0.12,
    "reverse_require_idle": true,
    "reverse_idle_max_pct": 5.0,
    "reverse_mode": "axis",
    "reverse_pct": -25.0
  }
}
```

命令行选项：

```text
OpenVR_MSFS_Adapter.exe [--config PATH] [--no-autostart] [--debug]
```

- `--debug`：输出调试信息；除状态切换、油门回读、A/T 状态外，还会以约 10 Hz 记录 `Yoke raw` / `Airbus raw`（位置、四元数、旋转输入、旋转速度、Rudder 抑制、旋转中心补偿后的位置等），便于排查手感与旋转/Rudder 耦合问题。
- `--no-autostart`：覆盖配置，本次启动不自动开始适配器。
- `--config PATH`：使用指定配置文件。

注意：SimConnect 与 OpenVR 相关错误会显示在 GUI 和日志里；A/T 状态来自 `AUTOPILOT THROTTLE ARM` 与 `AUTOTHROTTLE ACTIVE` 两个 SimVar，显示为“自动油门：ARM=… A/T=接通/未接通”。如果 A/T 接通，手动油门会被 A/T 覆盖；这是 MSFS 的行为，不是适配器故障。需要手动油门时请先断开 A/T（三击 Trigger 或座舱 A/T 断开）。

## 从源码运行/构建

环境：Windows 10/11 64 位、Python 3.10+（本项目使用 3.13.7）。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

构建 onefile exe：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\build.ps1
```

`build.ps1` 使用 PyInstaller，把 `bin\SimConnect.dll`、`SimConnect.cfg`、`openvr` 和 `SimConnect` Python 包打进 `dist\OpenVR_MSFS_Adapter.exe`。`bin\SimConnect.dll` 来自 Python `SimConnect` 包（64 位）；若缺失，重新安装依赖并从 site-packages 复制。

常用调试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --debug --no-autostart
```

程序退出时会尝试把 Yoke/Sidestick 与 Rudder 置中并释放油门抓取状态；如果异常结束，请重新启动程序或检查游戏控制状态。

## 故障排查

### SimConnect 连不上

- 确认 MSFS 已经进入实际飞行，而不是仅停在主菜单。
- 检查 `%APPDATA%\Microsoft Flight Simulator 2024\SimConnect.xml` 是否启用了本机 IPv4 端口 500（本项目 `SimConnect.cfg` 也使用 127.0.0.1:500）。
- 启动顺序建议：MSFS 加载完成 → 启动适配器；或适配器等待后点击开始。
- 查看日志中的 `SimConnect 不可用` / `Did not find Flight Simulator running` 信息。

### OpenVR 连接不上

- 先启动 SteamVR，并确认 Pico 手柄已唤醒、SteamVR 中左右手均被追踪。
- 本项目使用 OpenVR 后台模式；无需启动 SteamVR 的“房间设置”或额外 overlay。
- 查看日志中的 `OpenVR 已连接` 与左右手 `控制器状态`。
- 如果 HMD/控制器休眠，姿态会显示无效；唤醒后重新抓取。

### 油门停在 45% 左右 / 无法到慢车

- 请使用本版本（已修正 `AXIS_THROTTLE1_SET` 的双极轴换算）。
- 检查 GUI 的自动油门状态；A/T 接通时手动油门会被覆盖。
- 如果使用了普通 `THROTTLE1_SET`/`THROTTLE2_SET` 事件，请恢复默认的 `AXIS_THROTTLE1_SET`/`AXIS_THROTTLE2_SET`。

### Reverse 无法进入

- Reverse 默认要求油门处于怠速（<5%）；先把双发油门收回到慢车。
- 按住右手 Trigger 并向后拉超过 12 cm；不需要长按（最短按住时间为 0）。
- 如果油门已经进入反推/保持异常，检查油门下限和 `gestures.reverse_pct`；默认 -25%。
- 切换到 `reverse_mode: event` 可发送 `THROTTLE_REVERSE_THRUST` 事件，但默认 737 测试使用 `axis` 模式。

### 空客模式方向相反或没有反应

- 空客模式依赖手柄姿态；如果转动方向相反，在 GUI 勾选对应反转项。
- 松手回中需要 `auto_center` / `rudder_auto_center` 为 true。
- 空客模式的 Roll/Pitch 使用抓取时的姿态作为零点，不是世界绝对角度；请手持手柄以舒适角度抓取后再旋转。左右滚转对称性问题可通过 `rotation_frame` 切换参考系，或检查 `max_roll_deg`/`max_pitch_deg` 与灵敏度。
- 如果完全没有 Roll/Pitch 数值变化，查看日志中是否有 `Airbus sidestick` 与 `Airbus 输入` 调试行；确认 SteamVR 正确提供了姿态。
- 如果旋转时 Rudder 仍被带动：先查看 `--debug` 下的 `Airbus raw` 中 `pivot_pos` 与 `lateral`；微调 `rudder_pivot_x_m/y_m/z_m`（手柄局部坐标，米），或增大 `rudder_rotation_slip_m`。如果 Rudder 平移不够灵敏，减小横移死区、增大 `rudder_travel_m` 或灵敏度。
- Rudder 完全不动时：检查 `rudder_enabled`、`rudder_ignore_rotation`，并确认横向平移超过了旋转漂移死区；本机已用默认 2 cm 死区实测可控制。

### 波形/方向问题

- 波音模式 Yoke 的默认 `invert_roll/invert_pitch` 为 true（适配实测的 737 MAX）。
- Rudder 若方向相反，勾选对应模式的 Rudder 反转项。

### 原生 MSFS VR 交互

MSFS 自带的 VR 手柄抓取使用 Trigger 以及部分 Squeeze 组合。右手 Trigger 手势可能与 MSFS 原生点击/抓取并存；如果触发手势时正在指向某个驾驶舱控制，可能同时触发原生交互。请在触发手势时避免指向可交互物体，或在 MSFS 控制设置中调整原生绑定。本适配器无法关闭 MSFS 内部原生交互。

## 已知限制

- 仅在 Pico 4 + Pico Connect + 同版本 SteamVR 上实测；其他手柄/驱动可能暴露不同的按钮位与姿态。
- 空客 Rudder 的旋转中心偏移默认值按本机 Pico 手柄握持方式实测校准；不同握法/手型建议在 GUI 调整 `rudder_pivot_x/y/z_m`，或设为 0 关闭补偿。
- 空客模式的 Sidestick 固定在左手；右手仍为油门与 Trigger 手势。
- 波音模式的额外 Rudder 轴目前只提供左右摇杆 X/Y；不支持触发器作为 Rudder 轴，因为触发器不是居中轴。
- 使用 SimConnect 事件而非 Input Events API；某些深度自定义系统或第三方机模可能不响应默认事件。
- 切换模式在桌面 GUI 中进行，不能在 VR 内切换。
- 自定义 MSFS 默认输入配置若被游戏更新覆盖，可能影响摇杆/刹车的旧映射；请保留备份后重新应用。
- 油门事件是双极轴；如需其他机模精确油门百分比，请按该机模的 throttle axis 校准修改事件或在 GUI 调整灵敏度/范围。

## 开发结构与测试

- `ovrmsfs/openvr_reader.py`：SteamVR 设备识别、legacy 按钮/轴、位置与姿态四元数。
- `ovrmsfs/quat.py`：四元数矩阵转换与旋转。
- `ovrmsfs/mapping.py`：波音/空客模式状态机、油门、手势、反向推力、Rudder。
- `ovrmsfs/simconnect_bridge.py`：SimConnect 连接、SimVar 读取、事件发送、自动油门状态。
- `ovrmsfs/engine.py`：后台线程、连接重试、状态发布、配置热应用。
- `ovrmsfs/gui.py`：Tkinter GUI。
- `ovrmsfs/config.py`：默认值、合并、校验、原子保存。
- `tests/`：纯映射/四元数/事件换算单元测试（当前 24 项，全部通过）。

2026-12 测试记录（用户实测，MSFS 2024 1.9.37.0 + 737 MAX 8）：

- 波音模式 Yoke 方向与反转生效。
- 双发油门、松手保持、慢车可达。
- Trigger 双击 TOGA、三击 A/T 断开。
- 油门怠速 + Trigger 后拉 Reverse 生效（空客/波音模式的右手手势共用）。
- 波音左半圆 Yoke：上移 = 右滚、下移 = 左滚可完成左右满滚，较旧水平平移左滚明显改善。
- 空客模式：旋转参考系改为房间/前向（以及可切换手柄抓取姿态）后，左右滚转对称，俯仰正常。
- 空客 Rudder：加入旋转中心偏移补偿（本机实测约 Y=3.8 cm、Z=10.8 cm）后，绕手柄重心/手腕旋转不再带动 Rudder，横向平移手掌仍可控制 Rudder；此前曾因早期“全部重置横移”的抑制方案导致 Rudder 不动，该问题已修正。

## 贡献者

- **Misaka14927**：项目作者，提出需求、提供 Pico + SteamVR + MSFS 测试环境并进行实机验证。
- **DeepSeek**：AI 编码助手（DeepSeek Harness），负责代码实现、调试、自动化测试与文档。

完整名单见 [CONTRIBUTORS.md](CONTRIBUTORS.md)。

## 许可

本项目按 **GNU Affero General Public License v3.0（AGPL-3.0）** 发布，因为依赖并随打包结果使用了 AGPL 许可的 SimConnect Python 包。详见根目录 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与 `licenses/`。如果你需要闭源或商业分发，请先替换为不含 AGPL 依赖的 SimConnect 客户端实现并重新评估许可。
