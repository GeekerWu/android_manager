🚀 流式视频驱动 MuJoCo 仿真系统设计文档

  1. 项目目标

  实现从“原始视频流”到“MuJoCo 机器人关节控制”的低延迟、高稳定性实时闭环。
  - 核心目标：将 video_to_bvh 的离线处理逻辑转化为在线控制逻辑。
  - 关键指标：
    - 实时性：视觉处理延迟 $\leq$ 100ms（目标 30-60 FPS）。
    - 稳定性：消除 3D 推理产生的抖动，确保机器人运动平滑。
    - 可扩展性：支持后续轻松加入手部和面部模块。

  2. 系统架构图 (Data Flow)

  视频输入流 $\rightarrow$ [视频预处理] $\rightarrow$ [2D 检测模块] $\rightarrow$ [滑动窗口 Buffer] $\rightarrow$ [3D 姿态模型]
  $\rightarrow$ [骨架映射层] $\rightarrow$ [平滑滤波] $\rightarrow$ [MuJoCo 控制器]

  ---

  3. 模块详细设计

  3.1 视频预处理模块 (Frame Grabber)

  - 功能：从摄像头或视频文件获取连续帧，进行 Resize（如 1080p $\rightarrow$ 720p）和归一化。
  - 输出：cv2.Mat 类型的图像数据。

  3.2 2D 检测与滑动窗口 (Detection & Windowing)

  - 逻辑：调用现有的 get_detector_2d。
  - 滑动窗口实现：
    - 维护一个长度为 $N$ 的 collections.deque 队列。
    - 每收到一帧新的 2D 关键点，压入队列。
    - 当队列满足长度要求时，作为输入喂给 3D 模型。
  - 关键点：这是解决“时序模型”无法处理单帧问题的核心。

  3.3 3D 姿态推理模块 (Inference Engine)

  - 功能：封装 TemporalModel。
  - 输入：$N$ 帧的 2D 关键点序列。
  - 输出：当前帧的 3D 关键点坐标 $(x, y, z)$。
  - 优化：利用 causal=True 确保推理的因果性。

  3.4 骨架映射层 (Kinematic Mapper) - 关键步骤

  - 功能：将 3D 关键点坐标转换为机器人可识别的欧拉角（或四元数）。
  - 处理流程：
    a. 选择骨架：调用 h36m_skeleton 或 smartbody_skeleton。
    b. 坐标转换：应用轴向对齐（如 $X \rightarrow -X$ 等）。
    c. 点到角计算：基于骨骼层级结构计算每个关节的旋转角度。
    d. 解耦映射：为后续加入手部做准备，定义好“躯干映射”和“手臂映射”。

  3.5 平滑滤波与控制 (Smoothing & Controller)

  - 平滑逻辑：采用 EMA（指数移动平均）滤波 处理 欧拉角 变化。
    - 公式：$\theta_{smooth} = \alpha \cdot \theta_{new} + (1-\alpha) \cdot \theta_{prev}$
  - MuJoCo 驱动：
    - 在独立线程中运行 MuJoCo 仿真循环（如 500Hz）。
    - 每当收到新的平滑欧拉角时，更新 mj_data.qpos 或 mj_data.ctrl。
    - 外rapolation（可选）：如果模型输出频率低，利用当前速度向量在两个预测点间进行线性外推，保证仿真不卡顿。

  ---

  4. 并发与线程模型

  为了保证实时性，系统必须采用多线程架构：

  - 线程 A（视觉采集线程）：负责抓图、2D检测、模型推理。频率：~30 FPS。
  - 线程 B（数据处理线程）：负责滑动窗口、Mapping转换、滤波。频率：~30 FPS。
  - 线程 C（MuJoCo 仿真线程）：负责执行 mj_step。频率：500+ FPS。
  - 通信机制：使用 线程安全队列 (Queue) 或 共享内存 传递最新的 3D 姿态数据。

  ---

  5. 实现路线图 (Roadmap)

  Phase 1: 基础框架（明天开始）

  - [ ] 创建 streaming_driver.py 基础类。
  - [ ] 实现滑动窗口 Buffer。
  - [ ] 打通 2D $\rightarrow$ 3D $\rightarrow$ 欧拉角 的全链路（先在屏幕上打印角度）。

  Phase 2: 仿真对接

  - [ ] 集成 MuJoCo 环境加载。
  - [ ] 实现平滑滤波。
  - [ ] 完成“视觉 $\rightarrow$ 仿真”的闭环，观察机器人在视频中同步运动。

  Phase 3: 优化与扩展
  - [ ] 优化延迟（引入预测补偿）。