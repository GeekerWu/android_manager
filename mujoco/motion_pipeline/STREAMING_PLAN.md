# 全局 Claude 配置

## 行为准则
- 修改代码前先理解整体架构
- 不要在没有确认的情况下进行大规模重构
- 每次修改后暂时不需要运行相关测试

## 代码风格
- 优先使用函数式编程
- 变量命名使用 camelCase（JS/TS），snake_case（Python）
- 注释使用英文，代码使用英文

## 多项目工作规范
- 工具调用时需要考虑当前系统是windows
- 在开始任何任务前，先读取项目根目录的 CLAUDE.md 
- 读取 .claude/context/ 下的上下文文件以了解项目历史
- 更新 ROADMAP.md 的任务状态（[ ] → [-] → [x]）
- 当我进入到某一个子项目的文件夹中时，需要再检查一下子文件夹中的CLAUDE.md，它是对当前子文件夹中的子项目的描述

# 核心架构设计 (STREAMING_PLAN.md 核心内容)

## 核心引擎职责划分
- **vision_engine.py (视觉引擎)**:
  - 负责**端到端的视觉感知转换**。
  - 职责：
    - 2D 关键点检测 (Alphapose)。
    - **3D 坐标推理**：维护滑动窗口 (Sliding Window) 并利用 `TemporalModel` 将 2D 序列转换为 3D 坐标。
  - 输出：高精度的 3D 关键点。

- **processor.py (数据处理器)**:
  - 负责**机器人状态转换与平滑**。
  - 职责：
    - 接收 3D 关键点。
    - **骨架映射 (Kinematic Mapping)**：利用 `bvh_skeleton` 将 3D 坐标映射为机器人关节数据（如欧拉角）。
    - **平滑滤波 (EMA Smoothing)**：消除映射过程中的抖动。
  - 输出：平滑后的机器人状态数据。

## 数据流向 (Data Flow)
视频输入流 $\rightarrow$ **[vision_engine.py]** (2D $\rightarrow$ 3D) $\rightarrow$ **[processor.py]** (Mapping + Smoothing) $\rightarrow$ **[sim_engine.py]** $\rightarrow$ MuJoCo 仿真
