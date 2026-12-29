# euler_converter.py 说明

实时 **3D 关键点 → 欧拉角 channel** 转换器：`Pose3DTransformer.update_and_infer()` 的输出
喂进来，返回 `SmartBodySkeleton.pose2euler()` 的扁平 channel，供 `mujoco_driver.py`
直接下发。骨架与 `video_to_bvh/videopose.py` 默认 BVH 用的是同一个
（`bvh_skeleton/smartbody_skeleton.py`），所以 channel 布局与
`ACTUATOR_TO_BVH_MAPPING` 对齐。实时链路不再写 BVH 文件。

> 细节以代码注释为准，本文只讲结构与关键约定。

## 接口

```python
converter = RealtimeEulerConverter(calibration_frames=30, score_thr=0.3)
channel = converter.update(kpts_3d, scores_17)   # None = 仍在校准 / 本帧无效
converter.header_ready          # bool，是否已建好 header
converter.channel_layout        # {关节名: channel 起始下标}，校准前为 None
converter.reset()               # 丢弃 header 与校准窗口
```

- 输入 `kpts_3d`：`(17, 3)` H36M 世界系（`x=水平, y=深度, z=向上`）。
- 输入 `scores`：COCO-17 置信度，`(17,)` 或 `(1, 17)` 均可；`None` 时只做
  形状/有限性/退化检查。
- 输出 `channel`：根关节位置 3 + 根欧拉 3，之后每个非 EndSite 关节 3 个欧拉角
  （度），顺序为 header 遍历顺序，见 `channel_layout`。

## 坐标换轴

SmartBody 期望 Y-up，每帧先换轴 `(-X, Z, Y)` 再调 `pose2euler`——与
`write_smartbody_bvh` 一致。`pose2euler` 本身不读 header 的 offset，只用其
拓扑与 rotation order。

## 有效帧判定（`_is_valid`）

- 形状必须是 `(17, 3)` 且全有限。
- **只有髋门槛会拒帧**：左右髋（COCO 11/12）均值 `< score_thr` → 返回 `False`
  （根位置/朝向由髋决定，髋不可靠整帧不可信）。
- 肩（5/6）、膝（13/14）、踝（15/16）低分**不拒帧**，只记入
  `low_score_joints`（`[(coco_idx, score), ...]`），留给 `mujoco_driver`
  按 actuator 冻结。
- 退化守卫：H36M 左右肩（11/14）、左右髋（1/4）间距 < 1e-6 → 拒帧。
- 被拒帧不进校准窗口；`last_reject_reason` 记录拒因，`valid_count` 累计有效帧数。

## 校准

`_window` 是 `deque(maxlen=calibration_frames)`。攒满 30 个有效帧后用
`get_bvh_header(window)` 建一次 header；之后每新增 30 个有效帧重建一次
（只刷新骨长 offset，欧拉数学不受影响）。校准完成前 `update()` 一律返回 `None`。

## 离线自检

```powershell
python euler_converter.py <poses.npy> [--calibration_frames 30] [--score_thr 0.3]
```

`poses.npy` 形状为 `(T, 17, 3)`，打印第一个校准成功的 channel 后退出。

## 诊断

校准完成后每帧会 `print("Header ready: ...")`；校准期间看不到该打印即说明
header 尚未建成，应结合 `last_reject_reason` / `valid_count` 判断是卡在髋门槛
还是有效帧不足。
