# Third-party notices

本文档是 OpenVR MSFS Adapter 所用第三方组件及许可的说明。随源码提供的 `licenses/` 目录包含可直接查阅的许可全文；分发可执行文件时请同时保留本文件和 `licenses/`。

## SimConnect (Python package) 0.4.26

- 用途：连接 Microsoft Flight Simulator 的 SimConnect 客户端、读取 SimVar、发送 SimConnect 事件。
- 许可：GNU Affero General Public License v3.0（AGPL-3.0）。全文见 [`licenses/SimConnect-Python-AGPL-3.0.txt`](licenses/SimConnect-Python-AGPL-3.0.txt)。
- 本项目直接依赖并随 Python 源码/打包结果使用该库，因此本项目整体按 AGPL-3.0 发布（见根目录 `LICENSE`）。
- 该包内置 64 位 `SimConnect.dll` 分布式文件（本项目随包放置于 `bin/SimConnect.dll`）。该 DLL 属于 Microsoft Flight Simulator / SimConnect SDK 的客户端组件，使用和再分发同时受 Microsoft 的相关许可约束。

## pyopenvr / OpenVR

- 用途：通过 SteamVR OpenVR API 读取 Pico 手柄状态与姿态。
- Python 绑定：`openvr` 2.18.401；许可：BSD 3-Clause，Copyright (c) 2016 Christopher Bruns。全文见 [`licenses/pyopenvr-BSD.txt`](licenses/pyopenvr-BSD.txt)。
- 其中包含 Valve 的 OpenVR API 二进制组件；OpenVR/SteamVR 本身不随本项目分发，由用户在 Steam 中安装。

## MSFS 2024 / 737 MAX 8

- 本项目不包含 Microsoft Flight Simulator、Asobo 737 MAX 8、Pico Connect 或 SteamVR 的任何文件；这些软件由用户自行安装并受其各自许可约束。
- 本项目通过 SimConnect 与 MSFS 交互；MSFS 的运行、VR 原生交互与第三方机模的行为属于外部系统。

## PyInstaller

- 可执行文件使用 PyInstaller 6.22.3 打包；PyInstaller 的 bootloader 许可（GPLv2 with bootloader exception）及 Python/Tcl/Tk 等运行时许可属于打包产物的一部分，详见 PyInstaller 和 Python 官方许可文本。
