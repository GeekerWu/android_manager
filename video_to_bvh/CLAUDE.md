# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

### 🏗️ 项目结构与模块划分 (Architecture & Structure)
本项目的核心架构是一个典型的**数据处理管道 (Pipeline)**，目标是将输入的视频帧序列转换为标准化的三维动作捕获文件（BVH）。代码库的模块划分遵循输入 $\rightarrow$ 处理 $\rightarrow$ 输出的单向流程。

**主要模块和依赖关系：**

1.  **编排层 (`videopose.py`)**: 系统的入口点和控制器。它负责协调整个处理流程，从接收视频、调用检测器到最终编码输出，是所有功能调用的上级逻辑。
2.  **特征提取层 (Feature Extraction / `joints_detectors/`)**: 此层负责将原始的二维图像帧数据（Video Frames）转换为初步的 2D 关键点坐标。该模块高度解耦，不同的子模块（如 `Alphapose`, `hrnet` 等）可独立运行，但它们共同的职责是输出一致格式的 $(x, y)$ 关节坐标序列。
3.  **空间估计层 (Estimation Layer)**: 该层负责从帧间连续的 2D 关键点数据，运用时间步和运动学约束知识，将其提升并估计到完整的、三维度的全局关节空间 $(x, y, z)$。这是将“画面”转化为“骨骼动作”的关键转换。
4.  **输出编码层 (Output Encoding)**: 接收最终的 3D 关键点序列流，并负责按照 BVH 格式的标准协议，高效地封装和写入运动轨迹数据。

**核心信息流（Workflow）：**
$$\text{视频输入} \xrightarrow{\text{Frame Stream}} \text{2D 检测器} \rightarrow \text{2D 关节坐标} \xrightarrow{\text{3D 转换/时序估计}} \text{3D 关节序列} \xrightarrow{\text{BVH 编码}} \text{最终 BVH 文件}$$

---

### 🌊 核心业务流程 (Core Workflow: Video to BVH)
项目的主要任务是一个完整的视频到骨架动作捕获的流水线。开发人员应将关注点放在以下三个连续阶段：

1.  **输入处理**: 从指定目录（如 `outputs/inputvideo/<video>.mp4`）读取原始视频文件，并进行帧级别的解耦。
2.  **关键帧提取与跟踪**: 核心任务是在每一帧上执行 2D 检测和姿态估计。由于运动连续性至关重要，必须确保所有检测器在时间轴上有无缝的输出衔接（即：当前帧的关键点数据是上一帧数据的自然延伸）。
3.  **序列化输出**: 将连续的时空维度 $(t, x, y, z)$ 的三维关键点流，通过专业的编码器转换为符合 BVH 格式规范的文件。

---

### 🛠️ 开发与工具链 (Development & Tooling)
由于本项目架构依赖于 Python 生态和特定的科学计算库，其“构建”过程即是运行完整的处理流水线。

**A. 环境配置 (Setup)**
必须严格遵循以下步骤安装核心依赖，并确保 CUDA/PyTorch 版本匹配：
`pip install torch==2.9.0 torchvision==0.24.0 torchaudio==2.9.0 --index-url https://download.pytorch.org/whl/cu128 --force-reinstall`

**B. 运行与开发命令 (Execution)**
本项目不依赖传统 `Makefile` 或简单的打包工具；主要流程是通过执行脚本来驱动。

*   **单元/模块测试**: 由于没有全局的 `make test` 命令，测试应在各个 Detector 模块内部进行。请查阅 `./joints_detec
         -tors/<DetectorName>/README.md` 文件以获取该特定模块（如 AlphaPose）的本地测试运行命令。                                  
      43 -                                                                                                                         
      44 ----                                                                                                                      
      45 -
      46 -### 📜 开发关键约定 (Critical Conventions)
      47 -这些是理解和修改代码时必须遵循的行为准则，不应作为一般建议出现：
      48 -
      49 -1.  **硬依赖管理**: PyTorch、CUDA 和相关网络权重 (`*.pth` / `*.weights`) 的版本锁定至关重要。除非更换了基础架构目        
         -标，否则任何对环境配置的变动都极可能导致运行时失败。                                                                     
      50 -2.  **前向兼容性约束**: 模块之间的接口（尤其是 2D -> 3D keypoint 输出结构）具有严格的强耦合性。修改任一检测器或转        
         -换逻辑时，必须同步检查并更新编排层 (`videopose.py`) 中所有调用该输出格式的位置。                                         
      51 -3.  **历史兼容性修补 (Bug Fixes)**: 代码库的历史版本记录了环境依赖冲突的临时修复（如 `fn.py` 的特定导入替换）。在        
         -进行重构时，必须注意这些已应用的、非标准化的代码规避措施。    

*   **运行完整流水线**: 执行顶层编排脚本，并提供必要的输入参数（例如：`python videopose.py --input <path> --output <path>`）。
*   **单元/模块测试**: 由于没有全局的 `make test` 命令，测试应在各个 Detector 模块内部进行。请查阅 `./joints_detectors/<DetectorName>/README.md` 文件以获取该特定模块（如 AlphaPose）的本地测试运行命令。