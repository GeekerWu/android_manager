# webcam.py 说明

实时摄像头姿态估计 Demo：**2D 检测 → 2D→3D 推理 → 双窗口可视化**。

- 2D：RTMPose（ONNX，全身 133 点）经 `onnxruntime` 推理
- 3D：`Pose3DTransformer`（时序 Transformer，输入 COCO-17 的 2D 点，输出 H36M-17 的 3D 点）
- 显示：OpenCV 窗口画 2D 骨骼；matplotlib 持久 3D 窗口画 3D 骨骼

> 细节以代码注释为准，本文只讲结构与关键约定。旧备份 `webcamnew.py` / `webcambak.py` 不用。

## 运行

```powershell
python webcam.py ./models/rtmposefullbody.onnx ./models/pretrained_h36m_detectron_coco.bin --camera_index 0
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `onnx_file`（位置参数） | —（必填） | RTMPose ONNX 权重 |
| `h36m_file`（位置参数） | —（必填） | 3D 模型 `.bin` 权重 |
| `--camera_index` | `0` | 摄像头编号 |
| `--device` | `cpu` | `cpu` / 其他值走 CUDA provider |
| `--score_thr` | `0.3` | 2D/3D 显示的置信度阈值 |
| `--mujoco` | 关 | 同时用欧拉角驱动 fullbody MuJoCo 模型（校准完成后懒加载驱动器） |
| `--mujoco_model` | 默认 `model/fullbody/mjcf/fullbody_mujoco_update.xml` | MuJoCo MJCF 路径 |

按 `q` 退出。单帧异常只跳过该帧，不退出循环。

## 主循环流程（`main()`）

```
读帧 → preprocess → inference(2D) → postprocess
     → 取前 17 点 (COCO-17) → normalize_screen_coordinates (归一化到 [-1,1], w=1000, h=1002)
     → pose_engine.update_and_infer → kpts_3d
     → visualize(2D) + draw_3d_pose(3D)
```

初始化顺序：摄像头 → 3D 引擎 → 2D 会话；输入尺寸从 ONNX 会话读取（`192×256`）。

## 2D 部分

| 函数 | 职责 |
|---|---|
| `preprocess` | 整帧当作 bbox（`padding=1.25`），仿射变换到模型输入尺寸并归一化 |
| `build_session` / `inference` | 建 ONNX 会话；输出为 SimCC-x / SimCC-y 两路 |
| `postprocess` | SimCC 解码（argmax / `simcc_split_ratio=2.0`），换算回原图像素坐标；返回 `(keypoints, scores, idx)`，`idx[n,k]==k` 用于标注 |
| `visualize` | 只画前 18 个点（身体），低于 `thr` 的点/连线不画；`display_mode` 参数保留兼容、未用 |

仿射相关工具（`bbox_xyxy2cs`、`top_down_affine`、`get_warp_matrix` 等）为标准 top-down 预处理，与模型无关。

## 2D→3D 部分

- wholebody-133 的**前 17 个点即 COCO-17**，保持原始顺序取子集喂 3D 引擎。
- 归一化用 `motion_pipeline/common/camera.py:normalize_screen_coordinates`，与 `videopose.py` 一致（`[-1,1]`，不是 `[0,1]`）。
- 3D 推理内部有滑窗缓存，细节见 `pose3d_transformer.py`。

## 3D 可视化（`draw_3d_pose`）

- **持久窗口**：模块级 `_POSE3D_STATE` 只建一次 figure/axes，之后只更新数据，不重建（重建会频闪、且会重置视角）。
- **坐标换算（显示专用）**：世界系 `x=水平, y=深度, z=向上` → 显示系 `X=x*1000`（水平）、`Y=z*1000`（向上）、`Z=y*1002`（深度）；初始视角 `elev=90, azim=-90`（正视图）。1000/1002 不是输入归一化的逆变换。
- **置信度代理**：3D 模型不输出置信度，显示时借用当前帧 2D 的 COCO-17 置信度，经 `COCO2H36M_MAPPING` 重排到 H36M-17 顺序（眼/耳无对应 → 0；Hip 取左右髋均值；Spine/Thorax 无来源 → 0）。低于 `thr` 的点/连线隐藏；**Hip 低于 `thr` 则整帧不画**。
- 注意：低分 2D 点仍原样喂给 3D 模型，阈值只影响显示。

## 欧拉角 / MuJoCo（薄接入）

主循环在 `draw_3d_pose` 之后只做：

```
channel = euler_converter.update(kpts_3d, scores_17)   # 校准前/无效帧为 None
if args.mujoco and channel and driver 未建: MujocoDriver(channel_layout=..., score_thr=...)
if driver: driver.update(channel, scores=scores_17, score_thr=args.score_thr)
```

校准（攒 30 个有效帧建 header）、`(-X, Z, Y)` 换轴、`pose2euler` 调用都在
`euler_converter.py`；actuator 映射与 `data.ctrl` 下发都在 `mujoco_driver.py`，
实时链路不再经过 BVH 文件 / `bvh_parser`。不加 `--mujoco` 时只打印（debug 级）channel。
置信度过滤分两层：`euler_converter` 只卡髋（低分整帧拒），其余低分关节记入
`low_score_joints`；`mujoco_driver` 按 `JOINT_SCORE_DEPS` 依赖链冻结对应 actuator。

## 依赖文件

- `pose3d_transformer.py` — 3D 推理引擎
- `common/camera.py` — 2D 坐标归一化
- `euler_converter.py`（文档：`euler_converter.md`）— 3D 点 → 欧拉角
- `mujoco_driver.py`（文档：`mujoco_driver.md`）— 欧拉角 → MuJoCo（仅 `--mujoco` 时加载）
- `models/rtmposefullbody.onnx`、`models/pretrained_h36m_detectron_coco.bin`

## 已知小问题

- `parse_args` 中两个位置参数写了 `default` 但未设 `nargs='?'`，实际仍为必填。
- `safe_imshow` 已定义但未使用（主循环直接用 `cv2.imshow`）。
- `visualize` 的 `thr` 默认 `0.4`，主循环传入的是 `--score_thr`（默认 `0.3`）。
