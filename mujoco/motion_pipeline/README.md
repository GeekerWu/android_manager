# Motion Pipeline 实时驱动系统

该项目旨在实现从“原始视频流”到“MuJoCo 机器人关节控制”的低延迟、高稳定性实时闭环控制系统。

## 🚀 项目目标
- **实时性**：通过多线程架构确保视频处理与仿真循环解耦，目标延迟 $\leq$ 100ms。
- **稳定性**：通过滑动窗口 (Sliding Window) 和 EMA 平滑滤波消除 3D 推理产生的抖动。
- **闭环控制**：支持从视觉感知到机器人动作的端到端映射。

## 🏗 系统架构设计
系统采用高度解耦的模块化架构，确保各组件职责单一：

### 1. 视觉引擎 (`vision_engine.py`)
负责**端到端的视觉感知转换**。
- **核心职责**：
  - 执行 2D 关键点检测 (基于 AlphaPose/YOLO)。
  - 维护滑动窗口 (Sliding Window) 缓存最近的 2D 序列。
  - 利用 `TemporalModel` 将 2D 关键点序列转换为 3D 关键点坐标。
- **输出**：高精度的 3D 关键点。

### 2. 数据处理器 (`processor.py`)
负责**机器人状态转换与平滑**。
- **核心职责**：
  - 接收来自视觉引擎的 3D 关键点。
  - **骨架映射 (Kinematic Mapping)**：利用 `bvh_skeleton` 将 3D 坐标映射为机器人关节数据（如欧拉角）。
  - **平滑滤波 (EMA Smoothing)**：应用指数移动平均算法消除映射过程中的细微抖动。
- **输出**：平滑后的机器人状态数据。

### 3. 仿真引擎 (`sim_engine.py`)
负责**物理仿真与动作执行**。
- **核心职责**：
  - 加载 MuJoCo 环境。
  - 以高频（$\geq$ 500Hz）运行 `mj_step` 仿真循环。
  - 异步接收 `processor.py` 发送的最新状态，更新机器人 `qpos` 或 `ctrl`。

### 4. 主驱动程序 (`streaming_driver.py`)
负责**系统编排与多线程管理**。
- **核心职责**：
  - 建立生产者-消费者模型，解耦视觉推理（约 30 FPS）与仿真循环（$\geq$ 500Hz）。
  - 管理所有引擎的生命周期。

## 🚀 快速开始

### 视觉部分测试
在正式运行全流程驱动前，可先单独测试视觉流水线的 3D 推理能力：
```bash
python test_vision_pipeline.py
```
该脚本将启动摄像头并弹出窗口，实时展示 3D 关键点云。

### 全流程驱动
运行主驱动程序启动完整闭环：
```bash
python streaming_driver.py
```

## 📂 目录结构
- `vision_engine.py`: 2D $\rightarrow$ 3D 推理核心。
- `processor.py`: 3D $\rightarrow$ 欧拉角映射与平滑核心。
- `sim_engine.py`: MuJoCo 仿真逻辑。
- `streaming_driver.py`: 多线程编排入口。
- `common/`: 公共模型定义与工具函数。
- `joints_detectors/`: 第三方检测算法库。
- `bvh_skeleton/`: 骨架映射相关逻辑。
