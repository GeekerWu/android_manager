# bvh_to_mujoco 任务进展记录

## 当前状态
- **BVH 解析**：已通过 `bvh_parser.py` 成功解析原始数据，获取到 `joint_map`（含 `data_index`）和 `motion_data` 矩阵。
- **模型加载**：已成功加载 `robot_structure_real_size.xml` 模型，并获取到 `model.nactuator` 数量。
- **映射逻辑**：已建立从 `ACTUATOR_TO_BVH_MAPPING` 到 `joint_map` 的最终控制链条。
- **控制流**：采用了“数据流”架构。每一帧循环仅执行：读取特定通道 $\rightarrow$ 单位转换 $\rightarrow$ 下发到 `data.ctrl`。

## 已实现的映射配置
目前使用以下映射关系（待根据实际运行结果微调）：
- `right_leg_roll/up/outside` $\rightarrow$ `RightUpLeg` (通道 0, 1, 2)
- `right_knee/lowerleg` $\rightarrow$ `RightLeg` (通道 0, 1)
- `right_ankle_roll/foot` $\rightarrow$ `RightFoot` (通道 0, 1)
- （左侧对应对称映射）

## 当前待解决问题
1.  **动作对齐（Orientation Check）**：
    - 需要通过实际运行观察机器人的动作方向。
    - 如果动作反了，需要修改映射中的通道索引（如将 `0` 改为 `1`）或给数值加负号。
2.  **幅度缩放（Gain Adjustment）**：
    - 需要观察动作是否过大（撞到极限）或过小。
    - 可能需要在 `UNIT_CONVERSION` 基础上增加一个缩放系数。
3.  **程序稳定性**：
    - 确认当前“窗口瞬间关闭”的原因（是运行过快还是由于内部异常崩溃）。

## 下一步行动计划
1.  运行当前脚本并观察模型动作。
2.  记录每个关节的动作表现（正确、反了、不动、过大）。
3.  根据观察结果，批量更新 `ACTUATOR_TO_BVH_MAPPING` 里的索引和符号。
