1	# 已完成任务
2	- [x] **BVH 到 MuJoCo 动画复现**：已在 MuJoCo 中成功复现 BVH 转换动画。
3	- [x] **video_to_bvh 子项目整合**：已将 video_to_bvh 子项目整合到当前大项目中。
4	- [x] **全流程跑通测试 (Video -> BVH -> MuJoCo)**：已跑通从视频到 BVH 再到 MuJoCo 的整个流程。
5	- [x] **上肢动作模型建立与跑通**：已完成上肢动作模型的建立与初步跑通。
6	- [x] **腿部动作测试**：已确认腿部动作不明显是由于 BVH 动画源数据原因，故此项任务闭环。
7	- [x] [2026-12-17] **动作同步优化**：在配置项中加入各个关节的 `offset` 参数，解决当前存在的初始姿态对齐问题。
8	- [x] [2026-12-17] **全身体动作测试**：在完成 `offset` 调整后，进行整体动作的完整性测试。（注：大致匹配，可能存在少量误差）
- [x] [2026-12-25] **webcam 3D 可视化改造**（`mujoco/motion_pipeline/webcam.py`）：3D 姿态改用 matplotlib 持久窗口绘制（只更新数据、无频闪、可拖动旋转）；显示坐标反向还原输入归一化并换轴为像素量级、Y-up 前视图（`elev=90, azim=-90`，已实测朝向）。
- [x] [2026-12-25] **关键点 idx 标号贯通**：`postprocess` 返回 `(keypoints, scores, idx)`，`visualize` 按 idx 标号，便于在 2D 结果中预览与筛查身体点。
- [x] [2026-12-25] **2D 置信度迁移到 3D 显示**：3D 模型本身无置信度，现将当前帧 `scores[0, :17]` 透传给 `draw_3d_pose`；低于 `thr=0.4` 的点变灰半透明小点、标号隐藏，任一端低分的连线变灰虚线。已修复 `set_sizes` 须传 `np.array` 的绘制报错。（注：此版显示逻辑已被 2026-12-28 的 `draw_3d_pose` 重写取代。）
- [x] [2026-12-28] **重写 `draw_3d_pose`**（`mujoco/motion_pipeline/webcam.py`）：重写 3D 姿态绘制，修正 3D 关键点显示顺序问题。
- [x] [2026-12-29] **3D => MuJoCo 实时链路跑通**：`webcam.py` 经 `euler_converter`（3D 点 → 欧拉角，校准 30 帧）+ `mujoco_driver`（actuator 映射 + `data.ctrl` 下发）直接驱动 fullbody 模型，不再写 BVH 文件；大致流程已跑通。（注：部分关节旋转/角度可能未对齐，见明日任务。）
- [x] [2026-12-29] **置信度过滤分层**：`euler_converter._is_valid` 只卡髋均值，其余低分关节记入 `low_score_joints`；`mujoco_driver` 按 `JOINT_SCORE_DEPS` 依赖链冻结对应 actuator，避免单点低分冻结整条链路。
- [x] [2026-12-29] **脚本文档补齐**：新增 `mujoco/motion_pipeline/euler_converter.md` 与 `mujoco_driver.md`（结构/接口/关键约定，细节以代码注释为准）；同步更新 `webcam.md` 的欧拉角/MuJoCo 接入段落。
9	
10	# 待办任务
11	
12	### 核心流程与模型训练
13	- [ ] **训练数据采集**：将中间的参数、各个 Pose 点坐标和关节夹角作为训练数据。
14	- [ ] **模型训练与物理机器人联通**：训练出一个模型，并随后与物理机器人进行联通测试。
15	
16	### 明日任务 (2026-12-18)
17	- [ ] **关键点与夹角打印测试**：首先实现关键点位置和关节夹角的打印功能进行初步测试。
18	- [ ] **流式项目搭建**：在 `mujoco/motion_pipeline` 下搭建流式项目。已创建文件夹和 README，后续需编写核心逻辑与详细代码。
19	
20	### motion_pipeline 3D 后续
- [x] [2026-12-28] **低分 2D 点处理**：已通过 `draw_3d_pose` 重写解决——3D 显示按 `--score_thr` 过滤低分点/连线（Hip 低于阈值整帧不画），不再显示不可信的幻觉点位。
- [x] [2026-12-28] **身体点筛选与顺序对齐**：已通过 `draw_3d_pose` 重写解决——wholebody-133 前 17 个即 COCO-17，显示时经 `COCO2H36M_MAPPING` 映射到 3D 输出的 H36M-17 顺序，修正了 3D 点位显示顺序问题。

### 明日任务 (2026-12-30)
- [ ] **mujoco_driver 关节旋转/角度对齐**：逐关节核对 `ACTUATOR_TO_BVH_MAPPING` 的 `channel_idx`、gain、sign、offset 与 `pose2euler` 的 rotation order 是否匹配（重点：Hips/Spine/Spine3 链与左右腿/臂），修正方向相反或幅度不对的关节。
- [ ] **低分冻结实测**：遮挡/移出单肢验证对应 actuator 冻结、其余关节继续跟随，确认冻结后恢复跟随无跳变。
- [ ] **校准与窗口行为复核**：确认 30 帧校准、header 重建与 `Header ready` 打印在全身/半身场景下表现符合预期。

### 低优先级/未来规划
21	- [ ] **kimodo_bvh_parse 脚本开发**：用于适配 NVIDIA 生成的 BVH 文件转换（当前使用视频 AlphaPose 转化出的 BVH）。此功能用于支持未来的“文生动作”需求。优先级：最低。