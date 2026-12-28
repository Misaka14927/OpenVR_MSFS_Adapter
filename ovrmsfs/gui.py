"""Tkinter configuration and monitoring GUI."""

from __future__ import annotations

import copy
import logging
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from .config import DEFAULT_CONFIG, ConfigError, default_config, load_config, save_config
from .engine import AdapterEngine
from .logutil import RingBufferLogHandler
from .winutil import msfs_process_running


def _get_path(config: dict, key: str) -> Any:
    node: Any = config
    for part in key.split("."):
        node = node[part]
    return node


def _set_path(config: dict, key: str, value: Any) -> None:
    parts = key.split(".")
    node = config
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = value


def _kind_for(default_value: Any) -> str:
    if isinstance(default_value, bool):
        return "bool"
    if isinstance(default_value, int):
        return "int"
    if isinstance(default_value, float):
        return "float"
    return "str"


class MainWindow:
    def __init__(self, root: tk.Tk, engine: AdapterEngine, config: dict,
                 config_path: Path, log_handler: RingBufferLogHandler,
                 logger: logging.Logger, log_file: Path | None = None,
                 startup_error: str = "") -> None:
        self.root = root
        self.engine = engine
        self.config = copy.deepcopy(config)
        self.config_path = config_path
        self.log_handler = log_handler
        self.log = logger
        self.log_file = log_file

        self._vars: dict[str, tk.Variable] = {}
        self._var_kinds: dict[str, str] = {}
        self._var_labels: dict[str, str] = {}
        self._combo_maps: dict[str, dict[str, str]] = {}
        self._combo_reverse: dict[str, dict[str, str]] = {}
        self._log_last_sequence = 0
        self._closing = False
        self._stopping = False
        self._stop_thread: threading.Thread | None = None
        self._last_msfs_check = 0.0
        self._msfs_running = False

        self._configure_window()
        self._build_header()
        self._build_status_row()
        self._build_notebook()
        self._build_footer()
        self._load_vars(self.config, update_config=False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(50, self._update_loop)
        if startup_error:
            self.root.after(150, lambda: messagebox.showwarning(
                "配置提示", startup_error, parent=self.root
            ))

    # ------------------------------------------------------------------
    # window / widgets
    # ------------------------------------------------------------------
    def _configure_window(self) -> None:
        self.root.title("OpenVR MSFS Adapter — Pico / SteamVR → MSFS 2024")
        self.root.geometry("1140x900")
        self.root.minsize(1000, 760)
        self.root.option_add("*tearOff", False)
        style = ttk.Style(self.root)
        for theme in ("vista", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        for font_name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
            try:
                tkfont.nametofont(font_name).configure(family="Microsoft YaHei UI", size=10)
            except Exception:
                pass
        try:
            tkfont.nametofont("TkFixedFont").configure(family="Consolas", size=10)
        except Exception:
            pass

    def _build_header(self) -> None:
        header = ttk.Frame(self.root, padding=(10, 10, 10, 4))
        header.pack(fill="x")
        title = ttk.Label(header, text="OpenVR MSFS Adapter",
                          font=("Microsoft YaHei UI", 15, "bold"))
        title.pack(side="left")
        ttk.Label(header, text="   Pico 4 / SteamVR 手柄 → MSFS 2024",
                  foreground="#57606a").pack(side="left", padx=(4, 0))

        buttons = ttk.Frame(header)
        buttons.pack(side="right")
        self.start_button = ttk.Button(buttons, text="开始适配器", width=14,
                                       command=self._on_toggle_adapter)
        self.start_button.pack(side="left", padx=2)
        ttk.Button(buttons, text="保存并应用", command=self._on_apply).pack(side="left", padx=2)
        ttk.Button(buttons, text="重新加载", command=self._on_reload).pack(side="left", padx=2)
        ttk.Button(buttons, text="恢复默认", command=self._on_reset_defaults).pack(side="left", padx=2)

    def _build_status_row(self) -> None:
        frame = ttk.Frame(self.root, padding=(12, 0, 12, 6))
        frame.pack(fill="x")
        self._ovr_dot = tk.Label(frame, text="●", font=("Segoe UI", 12), fg="#8c959f")
        self._ovr_dot.pack(side="left")
        self._ovr_text = ttk.Label(frame, text="SteamVR: 未运行")
        self._ovr_text.pack(side="left", padx=(2, 18))
        self._sim_dot = tk.Label(frame, text="●", font=("Segoe UI", 12), fg="#8c959f")
        self._sim_dot.pack(side="left")
        self._sim_text = ttk.Label(frame, text="SimConnect: 未运行")
        self._sim_text.pack(side="left", padx=(2, 18))
        self._adapter_dot = tk.Label(frame, text="●", font=("Segoe UI", 12), fg="#8c959f")
        self._adapter_dot.pack(side="left")
        self._adapter_text = ttk.Label(frame, text="适配器: 已停止")
        self._adapter_text.pack(side="left")

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root, padding=(12, 4, 12, 8))
        footer.pack(fill="x")
        ttk.Label(footer, text=f"配置：{self.config_path}", foreground="#57606a").pack(side="left")
        if self.log_file is not None:
            ttk.Label(footer, text=f"    日志：{self.log_file}", foreground="#57606a").pack(side="left")
        self._save_status = tk.StringVar(value="")
        ttk.Label(footer, textvariable=self._save_status, foreground="#1a7f37").pack(side="right")

    def _new_tab(self, title: str) -> ttk.Frame:
        tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab, text=title)
        return tab

    def _build_notebook(self) -> None:
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(0, 4))

        overview = self._new_tab("状态")
        control_tab = self._new_tab("控制模式")
        yoke_tab = self._new_tab("左手 Yoke（波音）")
        airbus_tab = self._new_tab("空客模式")
        throttle_tab = self._new_tab("右手油门")
        gesture_tab = self._new_tab("手势 / Trigger")
        general_tab = self._new_tab("常规")
        simconnect_tab = self._new_tab("SimConnect")
        log_tab = self._new_tab("日志")

        self._build_overview(overview)
        self._build_control_mode_tab(control_tab)
        self._build_yoke_tab(yoke_tab)
        self._build_airbus_tab(airbus_tab)
        self._build_throttle_tab(throttle_tab)
        self._build_gesture_tab(gesture_tab)
        self._build_general_tab(general_tab)
        self._build_simconnect_tab(simconnect_tab)
        self._build_log_tab(log_tab)

    # ------------------------------------------------------------------
    # form helpers
    # ------------------------------------------------------------------
    def _add_label(self, parent: ttk.Frame, row: int, text: str) -> None:
        ttk.Label(parent, text=text).grid(row=row, column=0, sticky="w",
                                          padx=(4, 12), pady=4)

    def _add_entry(self, parent: ttk.Frame, row: int, key: str, label: str,
                   unit: str = "", width: int = 14) -> None:
        self._add_label(parent, row, label)
        default_value = _get_path(DEFAULT_CONFIG, key)
        kind = _kind_for(default_value)
        value = _get_path(self.config, key)
        var = tk.StringVar(value=str(value))
        self._vars[key] = var
        self._var_kinds[key] = kind if kind in ("int", "float") else "str"
        self._var_labels[key] = label
        box = ttk.Frame(parent)
        box.grid(row=row, column=1, sticky="w", pady=4)
        ttk.Entry(box, textvariable=var, width=width).pack(side="left")
        if unit:
            ttk.Label(box, text=unit, foreground="#57606a").pack(side="left", padx=(6, 0))

    def _add_check(self, parent: ttk.Frame, row: int, key: str, label: str) -> None:
        default_value = _get_path(DEFAULT_CONFIG, key)
        value = bool(_get_path(self.config, key))
        var = tk.BooleanVar(value=value)
        self._vars[key] = var
        self._var_kinds[key] = "bool"
        self._var_labels[key] = label
        ttk.Checkbutton(parent, text=label, variable=var).grid(
            row=row, column=0, columnspan=3, sticky="w", padx=(4, 0), pady=4
        )
        _ = default_value

    def _add_combo(self, parent: ttk.Frame, row: int, key: str, label: str,
                   values: tuple) -> None:
        self._add_label(parent, row, label)
        value = _get_path(self.config, key)
        if values and isinstance(values[0], tuple):
            pairs = [(str(display), str(config_value)) for display, config_value in values]
            choices = [display for display, _ in pairs]
            self._combo_maps[key] = {display: config_value for display, config_value in pairs}
            self._combo_reverse[key] = {config_value: display for display, config_value in pairs}
            display = self._combo_reverse[key].get(str(value), choices[0])
            var = tk.StringVar(value=display)
            combobox = ttk.Combobox(parent, textvariable=var, values=choices,
                                    state="readonly", width=34)
        else:
            var = tk.StringVar(value=str(value))
            combobox = ttk.Combobox(parent, textvariable=var, values=list(values),
                                    state="readonly", width=24)
        self._vars[key] = var
        self._var_kinds[key] = "str"
        self._var_labels[key] = label
        combobox.grid(row=row, column=1, sticky="w", pady=4)

    def _form_frame(self, parent: ttk.Frame, note: str = "") -> tuple[ttk.LabelFrame, int]:
        if note:
            ttk.Label(parent, text=note, wraplength=1030, justify="left",
                      foreground="#57606a").grid(row=0, column=0, columnspan=3,
                                                  sticky="w", pady=(0, 10))
            row = 1
        else:
            row = 0
        frame = ttk.LabelFrame(parent, text="映射参数", padding=10)
        frame.grid(row=row, column=0, columnspan=3, sticky="ew")
        parent.columnconfigure(0, weight=1)
        return frame, 0

    # ------------------------------------------------------------------
    # overview
    # ------------------------------------------------------------------
    def _build_overview(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text=("默认操作：左手 Grip = 抓取 Yoke（波音模式，默认左半圆上下移动滚转）或 Sidestick + Rudder（空客模式）；"
                  "右手 Grip = 抓取双发油门；右手 Trigger 按住并向后拉 = Reverse；双击 = TOGA，三击 = A/T Disconnect。"
                  " 控制模式与 Rudder 轴选择在“控制模式”页。先启动 SteamVR 并唤醒 Pico 手柄，再启动 MSFS 2024 并加载飞行。"),
            wraplength=1030, justify="left", foreground="#57606a").pack(anchor="w", pady=(0, 8))

        link = ttk.LabelFrame(parent, text="连接与手柄", padding=8)
        link.pack(fill="x", pady=(0, 8))
        self._left_detail = ttk.Label(link, text="左手：—", wraplength=1040)
        self._left_detail.pack(anchor="w", pady=2)
        self._right_detail = ttk.Label(link, text="右手：—", wraplength=1040)
        self._right_detail.pack(anchor="w", pady=2)
        self._sim_detail = ttk.Label(link, text="SimConnect：—", wraplength=1040)
        self._sim_detail.pack(anchor="w", pady=2)
        self._autothrottle_detail = ttk.Label(link, text="自动油门：—", wraplength=1040)
        self._autothrottle_detail.pack(anchor="w", pady=2)

        live = ttk.Frame(parent)
        live.pack(fill="x", pady=(0, 8))
        left_box = ttk.LabelFrame(live, text="Yoke / Sidestick（左手）", padding=8)
        left_box.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self._yoke_canvas = tk.Canvas(left_box, width=250, height=190,
                                      bg="#ffffff", highlightthickness=1,
                                      highlightbackground="#d0d7de")
        self._yoke_canvas.pack()
        cx, cy, radius = 125, 92, 70
        self._yoke_center = (cx, cy, radius)
        self._yoke_canvas.create_line(cx - radius - 12, cy, cx + radius + 12, cy,
                                      fill="#d0d7de")
        self._yoke_canvas.create_line(cx, cy - radius - 12, cx, cy + radius + 12,
                                      fill="#d0d7de")
        self._yoke_canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                                      outline="#d0d7de")
        self._yoke_canvas.create_text(cx, 12, text="机头向上", fill="#57606a")
        self._yoke_canvas.create_text(cx, 178, text="机头向下", fill="#57606a")
        self._yoke_canvas.create_text(cx + radius + 24, cy, text="右", fill="#57606a")
        self._yoke_canvas.create_text(cx - radius - 24, cy, text="左", fill="#57606a")
        self._yoke_dot = self._yoke_canvas.create_oval(cx - 6, cy - 6, cx + 6, cy + 6,
                                                       fill="#0969da", outline="#0550ae")
        self._yoke_values = ttk.Label(left_box, text="Aileron +0.000   Elevator +0.000")
        self._yoke_values.pack(pady=(6, 0))
        self._rudder_values = ttk.Label(left_box, text="Rudder +0.000")
        self._rudder_values.pack(pady=(2, 0))

        right_box = ttk.LabelFrame(live, text="Throttle / 手势（右手）", padding=8)
        right_box.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self._throttle_canvas = tk.Canvas(right_box, width=360, height=42,
                                          bg="#ffffff", highlightthickness=1,
                                          highlightbackground="#d0d7de")
        self._throttle_canvas.pack(pady=(6, 6))
        self._throttle_center_x = 180.0
        self._throttle_canvas.create_line(180, 4, 180, 38, fill="#8c959f", width=2)
        self._throttle_fill = self._throttle_canvas.create_rectangle(
            180, 9, 180, 33, fill="#1a7f37", outline=""
        )
        self._throttle_values = ttk.Label(right_box, text="Throttle 0.0%")
        self._throttle_values.pack(anchor="w")
        self._gesture_values = ttk.Label(right_box, text="Trigger 松开 | 点击 0 | Reverse 关",
                                         wraplength=500, justify="left")
        self._gesture_values.pack(anchor="w", pady=(6, 0))
        self._last_action_values = ttk.Label(right_box, text="上次动作：—",
                                             wraplength=500, justify="left")
        self._last_action_values.pack(anchor="w", pady=(2, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(0, 6))
        ttk.Button(buttons, text="释放并回中 Yoke", command=self._on_recenter).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="测试 TOGA", command=lambda: self._on_test("test_toga")).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="测试 A/T Disconnect", command=lambda: self._on_test("test_at_disconnect")).pack(side="left", padx=(0, 6))
        self._error_label = ttk.Label(parent, text="", foreground="#cf222e",
                                      wraplength=1040, justify="left")
        self._error_label.pack(anchor="w")

    # ------------------------------------------------------------------
    # settings tabs
    # ------------------------------------------------------------------
    def _build_general_tab(self, parent: ttk.Frame) -> None:
        note = ("适配器使用 SteamVR/OpenVR 的 standing tracking 坐标系：+X 向右、+Y 向上、-Z 为前。"
                "如果房间/坐姿的前向与默认不同，可在这里旋转“前向偏航偏移”。"
                "该偏移只影响手柄位移的左右/前后分解。")
        frame, row = self._form_frame(parent, note)
        self._add_check(frame, row, "general.auto_start", "程序启动时自动开始适配器"); row += 1
        self._add_entry(frame, row, "general.update_hz", "轮询频率", "Hz（20–120）"); row += 1
        self._add_entry(frame, row, "general.forward_yaw_deg", "前向偏航偏移", "度（-180–180）"); row += 1
        ttk.Label(frame, text=("提示：两轮刹车仍由 MSFS 内部输入配置控制。"
                               "本工具接管 Yoke/Sidestick、双发油门、可选 Rudder、Reverse、TOGA 与 A/T 断开。"
                               "波音模式的 Rudder 轴在“控制模式”页选择；空客模式的 Rudder 使用左 Grip 横移。"),
                  wraplength=980, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(12, 0)
        )

    def _build_control_mode_tab(self, parent: ttk.Frame) -> None:
        note = ("“波音模式”保留左 Grip 模拟 Yoke 的操作习惯：默认按左半圆以手柄上下移动滚转（上=右滚、"
                "下=左滚）、向后拉控制俯仰，也可切换为水平平移；并可选一个额外的居中摇杆轴控制 Rudder。"
                "“空客模式”模仿 VAU320：左 Grip 旋转控制 Sidestick 的滚转/俯仰，手掌横向平移控制 Rudder"
                "（带旋转中心偏移补偿）。两种模式的右手 Grip 油门与右手 Trigger 手势保持一致。"
                "切换后需点击右上角“保存并应用”。")
        frame, row = self._form_frame(parent, note)
        self._add_combo(frame, row, "control.mode", "控制模式", (
            ("波音模式（平移 Yoke）", "boeing"),
            ("空客模式（旋转 Sidestick）", "airbus"),
        )); row += 1
        self._add_combo(frame, row, "boeing_rudder.source", "波音模式 Rudder 轴", (
            ("关闭（沿用 MSFS 其他输入）", "off"),
            ("左摇杆 X", "left_stick_x"),
            ("左摇杆 Y", "left_stick_y"),
            ("右摇杆 X", "right_stick_x"),
            ("右摇杆 Y", "right_stick_y"),
        )); row += 1
        self._add_check(frame, row, "boeing_rudder.invert", "反转波音模式 Rudder 轴"); row += 1
        self._add_entry(frame, row, "boeing_rudder.deadzone", "摇杆死区", "0–0.5"); row += 1
        self._add_entry(frame, row, "boeing_rudder.sensitivity", "摇杆灵敏度", "×"); row += 1
        self._add_entry(frame, row, "boeing_rudder.smoothing_ms", "摇杆平滑", "毫秒"); row += 1
        ttk.Label(frame, text=("提示：如果在波音模式下选择摇杆轴，请确认 MSFS 原生输入配置中没有把同一轴"
                               "再次绑定到 Rudder，否则会出现双重输入。选择“关闭”时本适配器不发送"
                               "Rudder，完全沿用 MSFS 现有输入。空客模式的 Rudder 固定使用左 Grip 横移。"),
                  wraplength=980, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(12, 0)
        )

    def _build_yoke_tab(self, parent: ttk.Frame) -> None:
        note = ("【仅波音模式生效】左手 Grip（或所选按键）抓取后：默认把 Yoke 抽象为左侧半圆，"
                "沿半圆上移到顶端 = 向右滚转到底，下移到底端 = 向左滚转到底；手柄向后拉 = 抬机头。"
                "也可切换为旧版水平左右平移滚转。松手可选择自动回中。")
        frame, row = self._form_frame(parent, note)
        self._add_check(frame, row, "general.yoke_enabled", "启用左手飞行控制（Yoke / Sidestick）"); row += 1
        self._add_combo(frame, row, "general.yoke_grab_button", "抓取按键",
                        ("grip", "trigger")); row += 1
        self._add_combo(frame, row, "yoke.roll_axis", "滚转输入", (
            ("左半圆：上=右滚，下=左滚", "vertical"),
            ("水平平移：右=右滚，左=左滚", "horizontal"),
        )); row += 1
        self._add_entry(frame, row, "yoke.roll_travel_m", "滚转满偏转行程", "米"); row += 1
        self._add_entry(frame, row, "yoke.travel_m", "俯仰满偏转行程", "米"); row += 1
        self._add_entry(frame, row, "yoke.deadzone_m", "死区", "米"); row += 1
        self._add_entry(frame, row, "yoke.sensitivity", "灵敏度倍率", "×"); row += 1
        self._add_entry(frame, row, "yoke.smoothing_ms", "平滑时间", "毫秒"); row += 1
        self._add_check(frame, row, "yoke.auto_center", "松手后自动回中 Yoke"); row += 1
        self._add_entry(frame, row, "yoke.return_ms", "回中时间", "毫秒"); row += 1
        self._add_check(frame, row, "yoke.invert_roll", "反转滚转方向（上/下或左/右）"); row += 1
        self._add_check(frame, row, "yoke.invert_pitch", "反转俯仰（前后）"); row += 1
        ttk.Label(frame, text=("“左半圆”模式只使用手柄的垂直位移：向上满行程 = 右滚到底，"
                               "向下满行程 = 左滚到底，横向分量忽略；沿左半圆弧操作即可。"
                               "灵敏度 1.0 时，滚转和俯仰分别使用各自的满偏转行程。"
                               "若飞机实际响应与预期相反，可使用两个反转选项。"),
                  wraplength=980, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )

    def _build_airbus_tab(self, parent: ttk.Frame) -> None:
        note = ("【仅空客模式生效】左手 Grip 抓取后：手腕前后旋转控制 Sidestick 俯仰、左右旋转控制滚转；"
                "手掌/手腕横向平移控制 Rudder（VAU320 风格）。默认按 VAU320/SaccFlight 的房间/前向参考系"
                "提取旋转，也可切换为手柄抓取姿态参考系。旋转中心偏移会补偿 OpenVR 姿态原点与你手掌旋转中心"
                "之间的差异，因此只绕手柄重心旋转时不应再带动 Rudder；横向平移手掌仍会驱动 Rudder。"
                "松手按设置回中。")
        ttk.Label(parent, text=note, wraplength=1030, justify="left",
                  foreground="#57606a").grid(row=0, column=0, columnspan=2,
                                              sticky="w", pady=(0, 10))
        parent.columnconfigure(0, weight=1)
        columns = ttk.Frame(parent)
        columns.grid(row=1, column=0, columnspan=2, sticky="ew")
        columns.columnconfigure(0, weight=1)
        columns.columnconfigure(1, weight=1)

        sidestick = ttk.LabelFrame(columns, text="Sidestick（手腕旋转）", padding=10)
        sidestick.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        row = 0
        self._add_entry(sidestick, row, "airbus.max_pitch_deg", "俯仰最大角度", "度"); row += 1
        self._add_entry(sidestick, row, "airbus.max_roll_deg", "横滚最大角度", "度"); row += 1
        self._add_entry(sidestick, row, "airbus.deadzone_deg", "旋转死区", "度"); row += 1
        self._add_entry(sidestick, row, "airbus.sensitivity", "旋转灵敏度", "×"); row += 1
        self._add_entry(sidestick, row, "airbus.smoothing_ms", "旋转平滑", "毫秒"); row += 1
        self._add_check(sidestick, row, "airbus.invert_pitch", "反转俯仰（前后旋转）"); row += 1
        self._add_check(sidestick, row, "airbus.invert_roll", "反转滚转（左右旋转）"); row += 1
        self._add_check(sidestick, row, "airbus.auto_center", "松开 Grip 后自动回中"); row += 1
        self._add_entry(sidestick, row, "airbus.return_ms", "Sidestick 回中时间", "毫秒"); row += 1
        self._add_combo(sidestick, row, "airbus.rotation_frame", "旋转参考系", (
            ("房间/前向（VAU320 风格）", "world"),
            ("手柄抓取姿态（控制器自身轴）", "controller"),
        )); row += 1

        rudder = ttk.LabelFrame(columns, text="Rudder（手掌横向平移）", padding=10)
        rudder.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        row = 0
        self._add_check(rudder, row, "airbus.rudder_enabled", "启用空客模式 Rudder"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_travel_m", "Rudder 满偏行程", "米"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_deadzone_m", "Rudder 死区", "米"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_sensitivity", "Rudder 灵敏度", "×"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_smoothing_ms", "Rudder 平滑", "毫秒"); row += 1
        self._add_check(rudder, row, "airbus.rudder_invert", "反转 Rudder 方向"); row += 1
        self._add_check(rudder, row, "airbus.rudder_auto_center", "松开 Grip 后 Rudder 自动回中"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_return_ms", "Rudder 回中时间", "毫秒"); row += 1
        self._add_check(rudder, row, "airbus.rudder_ignore_rotation",
                        "旋转时忽略 Rudder 横向漂移"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_rotation_slip_m",
                        "旋转时忽略的横移死区", "米"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_rotation_threshold_dps",
                        "旋转判定阈值", "度/秒"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_rotation_hold_ms",
                        "旋转抑制保持时间", "毫秒"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_pivot_x_m",
                        "旋转中心偏移 X", "米"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_pivot_y_m",
                        "旋转中心偏移 Y", "米"); row += 1
        self._add_entry(rudder, row, "airbus.rudder_pivot_z_m",
                        "旋转中心偏移 Z", "米"); row += 1
        ttk.Label(rudder, text=("旋转中心偏移为手柄局部坐标（米），默认值按 Pico 手柄实测校准；"
                                "若更换握法可微调，设为 0 则关闭补偿。"
                                "若旋转时 Rudder 仍被带动，优先微调这三个偏移或增大旋转漂移死区。"),
                  wraplength=500, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )

    def _build_throttle_tab(self, parent: ttk.Frame) -> None:
        note = ("右手 Grip（或所选按键）抓取后，抓取点的前后位移映射到双发油门。"
                "抓取时会尝试读取飞机当前油门作为基准；松手后保持油门位置。")
        frame, row = self._form_frame(parent, note)
        self._add_check(frame, row, "general.throttle_enabled", "启用右手油门映射"); row += 1
        self._add_combo(frame, row, "general.throttle_grab_button", "抓取按键",
                        ("grip", "trigger")); row += 1
        self._add_entry(frame, row, "throttle.travel_m", "满行程位移", "米"); row += 1
        self._add_entry(frame, row, "throttle.deadzone_m", "死区", "米"); row += 1
        self._add_entry(frame, row, "throttle.sensitivity", "灵敏度倍率", "×"); row += 1
        self._add_entry(frame, row, "throttle.smoothing_ms", "平滑时间", "毫秒"); row += 1
        self._add_entry(frame, row, "throttle.min_pct", "最小油门", "%"); row += 1
        self._add_entry(frame, row, "throttle.max_pct", "最大油门", "%"); row += 1
        self._add_check(frame, row, "throttle.invert", "反转方向（向后推 = 加油门）"); row += 1
        self._add_check(frame, row, "throttle.read_sim_at_grab", "抓取时读取飞机当前油门"); row += 1
        ttk.Label(frame, text=("默认向前推（-Z 方向）为增加油门；若与直觉相反可启用反转。"
                               "读取当前油门需要 SimConnect 已连接并已进入飞行；否则使用本工具上次的值。"),
                  wraplength=980, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )

    def _build_gesture_tab(self, parent: ttk.Frame) -> None:
        note = ("右手 Trigger 同时用于 VR 点击。短按计数在“多击窗口”内累计："
                "2 次执行 Double 动作，3 次执行 Triple 动作。"
                "按住 Trigger 并把手柄向后拉超过距离阈值时进入 Reverse；"
                "默认要求油门处于怠速（与 VAU320 的反推互锁一致），松开 Trigger 退出。"
                "“最短按住时间”设为 0 表示不等待长按。")
        top = ttk.Frame(parent)
        top.grid(row=0, column=0, columnspan=3, sticky="ew")
        ttk.Label(top, text=note, wraplength=1030, justify="left",
                  foreground="#57606a").grid(row=0, column=0, sticky="w", pady=(0, 10))

        click = ttk.LabelFrame(top, text="双击 / 三击", padding=10)
        click.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        reverse = ttk.LabelFrame(top, text="Reverse", padding=10)
        reverse.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        top.columnconfigure(0, weight=1)
        top.columnconfigure(1, weight=1)

        r = 0
        self._add_check(click, r, "general.gestures_enabled", "启用手势（Reverse / 多击）"); r += 1
        self._add_combo(click, r, "gestures.trigger_button", "手势按键", ("trigger", "grip")); r += 1
        self._add_entry(click, r, "gestures.click_max_press_ms", "短按上限", "毫秒"); r += 1
        self._add_entry(click, r, "gestures.multi_click_window_ms", "多击窗口", "毫秒"); r += 1
        self._add_combo(click, r, "gestures.double_action", "双击动作",
                        ("TOGA", "AT_DISCONNECT", "NONE")); r += 1
        self._add_combo(click, r, "gestures.triple_action", "三击动作",
                        ("TOGA", "AT_DISCONNECT", "NONE")); r += 1

        r = 0
        self._add_check(reverse, r, "gestures.reverse_enabled", "启用 Reverse 手势"); r += 1
        self._add_entry(reverse, r, "gestures.reverse_long_press_ms", "最短按住时间",
                        "毫秒（0=只后拉）"); r += 1
        self._add_entry(reverse, r, "gestures.reverse_pull_m", "向后拉距离", "米"); r += 1
        self._add_check(reverse, r, "gestures.reverse_require_idle",
                        "仅油门怠速时允许 Reverse"); r += 1
        self._add_entry(reverse, r, "gestures.reverse_idle_max_pct", "怠速上限", "%"); r += 1
        self._add_combo(reverse, r, "gestures.reverse_mode", "Reverse 模式",
                        ("axis", "event")); r += 1
        self._add_entry(reverse, r, "gestures.reverse_pct", "Reverse 油门", "%（负值）"); r += 1
        self._add_entry(reverse, r, "gestures.reverse_restore_pct", "退出后油门", "%"); r += 1
        ttk.Label(top, text=("Reverse 模式 axis：直接向 SimConnect 发送负油门轴值（默认会作用于 737 反推）；"
                             "event：发送 “reverse_event” 并可由 “reverse_event_release” 退出。"
                             "两处事件名在 SimConnect 页设置。启用了“仅油门怠速时允许 Reverse”时，"
                             "需先把双发油门收至怠速上限以下，再按住 Trigger 向后拉。"),
                  wraplength=1030, foreground="#57606a", justify="left").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 0)
        )

    def _build_simconnect_tab(self, parent: ttk.Frame) -> None:
        note = ("SimConnect 事件名可在此修改。默认使用 MSFS 标准 SimConnect 事件："
                "AXIS_AILERONS_SET / AXIS_ELEVATOR_SET / AXIS_RUDDER_SET / "
                "AXIS_THROTTLE1_SET / AXIS_THROTTLE2_SET，"
                "AUTO_THROTTLE_TO_GA、AUTO_THROTTLE_DISCONNECT，以及 Reverse 事件。"
                "“Reverse 释放事件”可留空。")
        frame, row = self._form_frame(parent, note)
        fields = (
            ("simconnect.aileron_event", "副翼事件"),
            ("simconnect.elevator_event", "俯仰事件"),
            ("simconnect.rudder_event", "Rudder 事件"),
            ("simconnect.throttle1_event", "油门 1 事件"),
            ("simconnect.throttle2_event", "油门 2 事件"),
            ("simconnect.toga_event", "TOGA 事件"),
            ("simconnect.at_disconnect_event", "A/T 断开事件"),
            ("simconnect.reverse_event", "Reverse 事件"),
            ("simconnect.reverse_release_event", "Reverse 释放事件（可空）"),
        )
        for key, label in fields:
            self._add_entry(frame, row, key, label, width=36)
            row += 1
        ttk.Label(frame, text=("提示：事件由 MSFS 的 SimConnect 服务器接收；"
                               "如果某个事件名未被接受，运行日志（日志页）会显示 “SimConnect 不接受事件名”。"
                               "保存并应用后会自动重新映射。"),
                  wraplength=980, foreground="#57606a", justify="left").grid(
            row=row + 1, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )

    def _build_log_tab(self, parent: ttk.Frame) -> None:
        top = ttk.Frame(parent)
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="运行日志（同时写入程序目录下的日志文件）",
                  foreground="#57606a").pack(side="left")
        ttk.Button(top, text="清空显示", command=self._clear_log).pack(side="right")
        self._log_text = scrolledtext.ScrolledText(parent, height=30, wrap="word",
                                                   state="disabled", font="TkFixedFont")
        self._log_text.pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    # config form handling
    # ------------------------------------------------------------------
    def _load_vars(self, config: dict, update_config: bool = True) -> None:
        if update_config:
            self.config = copy.deepcopy(config)
        for key, var in self._vars.items():
            value = _get_path(self.config, key)
            if isinstance(var, tk.BooleanVar):
                var.set(bool(value))
            elif key in self._combo_reverse:
                var.set(self._combo_reverse[key].get(str(value), str(value)))
            else:
                var.set(str(value))

    def _collect_config(self) -> dict:
        cfg = copy.deepcopy(self.config)
        for key, var in self._vars.items():
            kind = self._var_kinds.get(key, "str")
            label = self._var_labels.get(key, key)
            if kind == "bool":
                value: Any = bool(var.get())
            else:
                raw = str(var.get()).strip()
                if kind == "str":
                    value = raw
                    if key in self._combo_maps:
                        mapped = self._combo_maps[key].get(raw)
                        if mapped is None:
                            raise ConfigError(f"{label} 的选项无效（当前 {raw!r}）")
                        value = mapped
                else:
                    try:
                        number = float(raw)
                    except ValueError as exc:
                        raise ConfigError(f"{label} 必须是数字（当前 {raw!r}）") from exc
                    if kind == "int":
                        if not number.is_integer():
                            raise ConfigError(f"{label} 必须是整数（当前 {raw!r}）")
                        value = int(number)
                    else:
                        value = number
            _set_path(cfg, key, value)
        from .config import validate_config
        validate_config(cfg)
        return cfg

    def _on_apply(self) -> None:
        try:
            cfg = self._collect_config()
            save_config(self.config_path, cfg)
        except (ConfigError, OSError) as exc:
            messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        self.config = cfg
        self.engine.apply_config(cfg)
        self._save_status.set("配置已保存并应用")
        self.log.info("配置已保存：%s", self.config_path)
        self.root.after(3000, lambda: self._save_status.set(""))

    def _on_reload(self) -> None:
        try:
            cfg = load_config(self.config_path)
        except ConfigError as exc:
            messagebox.showerror("重新加载失败", str(exc), parent=self.root)
            return
        self.config = cfg
        self._load_vars(cfg, update_config=False)
        self.engine.apply_config(cfg)
        self._save_status.set("已重新加载配置文件")
        self.root.after(3000, lambda: self._save_status.set(""))
        self.log.info("已重新加载配置：%s", self.config_path)

    def _on_reset_defaults(self) -> None:
        self.config = default_config()
        self._load_vars(self.config, update_config=False)
        self._save_status.set("已填入默认值（尚未保存）")
        self.root.after(3000, lambda: self._save_status.set(""))
        self.log.info("已恢复默认配置到界面（尚未保存）")

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def _on_toggle_adapter(self) -> None:
        if self._stopping:
            return
        if self.engine.running:
            self._stopping = True
            self.start_button.state(["disabled"])
            self.start_button.configure(text="正在停止…")
            self._stop_thread = threading.Thread(target=self._stop_engine_worker,
                                                 name="AdapterStop", daemon=True)
            self._stop_thread.start()
        else:
            self.engine.start()
            self.log.info("用户启动适配器")

    def _stop_engine_worker(self) -> None:
        self.engine.stop(timeout=4.0)

    def _on_recenter(self) -> None:
        if not self.engine.running:
            messagebox.showinfo("提示", "适配器尚未运行。", parent=self.root)
            return
        self.engine.submit("recenter")

    def _on_test(self, command: str) -> None:
        if not self.engine.running:
            messagebox.showinfo("提示", "适配器尚未运行。", parent=self.root)
            return
        status = self.engine.get_status()
        if not status.sim_connected:
            messagebox.showwarning("提示", "SimConnect 尚未连接，测试事件无法发送。",
                                   parent=self.root)
            return
        self.engine.submit(command)

    def _clear_log(self) -> None:
        self._log_text.configure(state="normal")
        self._log_text.delete("1.0", "end")
        self._log_text.configure(state="disabled")
        _lines, newest = self.log_handler.get_since(self._log_last_sequence)
        self._log_last_sequence = newest

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def _update_loop(self) -> None:
        if self._closing:
            return
        try:
            self._refresh()
        except Exception:
            self.log.exception("刷新界面时出错")
        self.root.after(66, self._update_loop)

    def _refresh(self) -> None:
        status = self.engine.get_status()
        running = self.engine.running
        now = time.monotonic()

        if now - self._last_msfs_check >= 0.5:
            self._msfs_running = msfs_process_running()
            self._last_msfs_check = now

        # Connection header
        if running:
            self._adapter_dot.configure(fg="#1a7f37")
            self._adapter_text.configure(text="适配器: 运行中")
            self._ovr_dot.configure(fg="#1a7f37" if status.ovr_connected else "#bf8700")
            self._ovr_text.configure(
                text="SteamVR: 已连接" if status.ovr_connected else "SteamVR: 等待 SteamVR"
            )
            self._sim_dot.configure(fg="#1a7f37" if status.sim_connected else "#bf8700")
            if status.sim_connected:
                self._sim_text.configure(text="SimConnect: 已连接")
            elif not self._msfs_running:
                self._sim_text.configure(text="SimConnect: 等待 MSFS 启动")
            else:
                self._sim_text.configure(text="SimConnect: 等待 SimConnect")
        else:
            self._adapter_dot.configure(fg="#8c959f")
            self._adapter_text.configure(text="适配器: 已停止")
            self._ovr_dot.configure(fg="#8c959f")
            self._ovr_text.configure(text="SteamVR: 未运行")
            self._sim_dot.configure(fg="#8c959f")
            self._sim_text.configure(text="SimConnect: 未运行")

        if self._stopping and not running:
            self._stopping = False
            self.start_button.state(["!disabled"])
        if self._stopping:
            self.start_button.configure(text="正在停止…")
        elif running:
            self.start_button.state(["!disabled"])
            self.start_button.configure(text="停止适配器")
        else:
            self.start_button.configure(text="开始适配器")

        # Controller and connection details
        self._left_detail.configure(text=self._controller_text("左手", status.left))
        self._right_detail.configure(text=self._controller_text("右手", status.right))
        sim_text = "SimConnect：已连接" if status.sim_connected else (
            "SimConnect：未连接" if running else "SimConnect：未运行"
        )
        if status.sim_error:
            sim_text += f"  （{status.sim_error}）"
        self._sim_detail.configure(text=sim_text)
        if status.sim_connected and (
                status.autothrottle_armed is not None
                or status.autothrottle_active is not None):
            armed = "开" if status.autothrottle_armed else "关"
            active = "接通（会覆盖手动油门）" if status.autothrottle_active else "未接通"
            self._autothrottle_detail.configure(
                text=f"自动油门：ARM={armed}   A/T={active}",
                foreground="#cf222e" if status.autothrottle_active else "#57606a",
            )
        elif not status.sim_connected:
            self._autothrottle_detail.configure(text="自动油门：—", foreground="#57606a")

        # Yoke live view
        aileron = float(status.yoke_aileron)
        elevator = float(status.yoke_elevator)
        cx, cy, radius = self._yoke_center
        px = cx + max(-1.0, min(1.0, aileron)) * radius
        py = cy - max(-1.0, min(1.0, elevator)) * radius
        self._yoke_canvas.coords(self._yoke_dot, px - 6, py - 6, px + 6, py + 6)
        self._yoke_canvas.itemconfigure(
            self._yoke_dot, fill="#0969da" if status.left_grab else "#8c959f",
            outline="#0550ae" if status.left_grab else "#6e7781",
        )
        self._yoke_values.configure(
            text=(f"Aileron {aileron:+.3f}   Elevator {elevator:+.3f}   "
                  f"SimConnect {int(round(aileron * 16383)):+d} / {int(round(elevator * 16383)):+d}"
                  f"   {'● 抓取中' if status.left_grab else ''}")
        )
        self._rudder_values.configure(
            text=f"Rudder {float(status.rudder):+.3f}   SimConnect {int(round(float(status.rudder) * 16383)):+d}"
        )

        # Throttle live view
        pct = max(-100.0, min(100.0, float(status.throttle_pct)))
        half = 180.0
        fill_x = half + (pct / 100.0) * half
        if fill_x >= half:
            self._throttle_canvas.coords(self._throttle_fill, half, 9, fill_x, 33)
            self._throttle_canvas.itemconfigure(self._throttle_fill, fill="#1a7f37")
        else:
            self._throttle_canvas.coords(self._throttle_fill, fill_x, 9, half, 33)
            self._throttle_canvas.itemconfigure(self._throttle_fill, fill="#cf222e")
        self._throttle_values.configure(
            text=(f"Throttle {pct:+.1f}%" + ("   [REVERSE]" if status.reverse_active else "")
                  + ("   ● 抓取中" if status.right_grab else ""))
        )

        gesture = (
            f"Trigger {'按下' if status.trigger_down else '松开'} | "
            f"点击计数 {status.click_count}（窗口 {status.click_window_ms} ms） | "
            f"Reverse {'开' if status.reverse_active else '关'}"
        )
        self._gesture_values.configure(text=gesture)
        self._last_action_values.configure(
            text=f"上次动作：{status.last_action or '—'}   ({status.last_event or '—'})"
        )
        if status.ovr_error or status.sim_error:
            error = " | ".join(part for part in (status.ovr_error, status.sim_error) if part)
        else:
            error = ""
        self._error_label.configure(text=error)

        # Log buffer
        lines, newest = self.log_handler.get_since(self._log_last_sequence)
        if lines:
            self._log_last_sequence = newest
            self._log_text.configure(state="normal")
            for _seq, line in lines:
                self._log_text.insert("end", line + "\n")
            total_lines = int(self._log_text.index("end-1c").split(".")[0])
            if total_lines > 6000:
                self._log_text.delete("1.0", f"{total_lines - 5000}.0")
            self._log_text.configure(state="disabled")
            self._log_text.see("end")

    @staticmethod
    def _controller_text(prefix: str, controller) -> str:
        if not controller.detected:
            return f"{prefix}：未检测到（请戴好头显并唤醒手柄）"
        pose = "有效" if controller.pose_valid else "无效"
        position = "—"
        if controller.position is not None:
            x, y, z = controller.position
            position = f"({x:+.2f}, {y:+.2f}, {z:+.2f})"
        return (
            f"{prefix}：{controller.serial or '?'}  姿态={pose}  "
            f"Grip={'按下' if controller.grip else '松开'}  "
            f"Trigger={'按下' if controller.trigger else '松开'}  位置={position}"
        )

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.engine.stop(timeout=3.0)
        except Exception:
            self.log.exception("关闭适配器时出错")
        self.root.destroy()
