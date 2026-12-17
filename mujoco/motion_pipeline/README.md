# Motion Pipeline Project Overview

这是一个从**视觉感知 (Vision)** 到 **机器人仿真 (MuJoCo Simulation)** 的端到端流式运动对齐流水线。

## 核心目标
实现从摄像头捕捉的 3D 姿态数据到 MuJoCo 仿真环境的低延迟、高精度、流式同步驱动。支持实时调参以解决复杂的坐标系对齐和关节映射问题。

---

## 项目结构与功能描述

### 1. `config/` (核心配置中心)
存放所有系统的参数配置文件，支持热重载（Hot-Reloading）。
- `mapping.json`: 关节映射表（Actuator $\rightarrow$ BVH Joint），包含 Gain, Sign, Offset。
- `camera.json`: 摄像机内参、外参、分辨率及坐标系校准参数。
- `pose_params.json`: PoseNet 模型路径、置信度阈值、关键点索引等。

### 2. `vision/` (视觉感知前端)
负责从物理世界获取原始数据。
- `camera_capture.py`: 多线程/异步读取摄像头图像流，保证采集的实时性。
- `pose_net_infer.py`: 加载 PoseNet 模型，将图像输入并推理出 3D 关键点坐标。

### 3. `processing/` (数据处理中间件)
核心转换逻辑，负责数据清洗和坐标系转换。
- `pose_to_bvh.py`: **核心转换模块**。将 PoseNet 输出的全局 3D 坐标转换为 BVH 格式的局部旋转（Local Rotations）。处理复杂的坐标系对齐。
- `filter_smooth.py`: 提供平滑算法（如卡尔曼滤波、一阶低通滤波），减少传感器噪声引起的抖动。

### 4. `sync/` (同步驱动层)
最终的控制逻辑，负责驱动仿真环境。
- `bvh_to_mujoco.py`: 接收 BVH 数据，根据 `mapping.json` 计算电机目标位置，并下发给 MuJoCo。
- `live_tuner.py`: 监控 `config/` 下的修改，实现“边跑边调”的流式调参功能。

### 5. `logs/` (日志与调试)
- 记录每帧的推理结果、转换后的旋转数据以及同步循环的步数统计。

---

## 整体数据流 (Workflow)

1.  **采集层**: `camera_capture.py` $\rightarrow$ 原始图像 $\rightarrow$ `pose_net_infer.py` $\rightarrow$ **3D 关键点**。
2.  **转换层**: **3D 关键点** $\rightarrow$ `pose_to_bvh.py` (坐标系对齐/分解) $\rightarrow$ **BVH 局部旋转数据**。
3.  **驱动层**: **BVH 数据** $\rightarrow$ `bvh_to_mujoco.py` (映射/插值) $\rightarrow$ **MuJoCo 控制指令**。
4.  **反馈环**: 用户修改 `config/*.json` $\rightarrow$ `live_tuner.py` $\rightarrow$ 实时更新驱动逻辑 $\rightarrow$ **MuJoCo 表现变化**。

---

## 关键技术难点
- **坐标系对齐 (Alignment)**：解决相机空间、BVH 空间与机器人物理空间的非线性映射。
- **非对易性处理**：处理旋转顺序导致的轴向偏移。
- **流式低延迟**：确保从图像输入到仿真反馈的延迟在可接受范围内。
