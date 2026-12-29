# mujoco_driver.py 说明

把 `euler_converter` 输出的欧拉角 channel 下发到 fullbody MuJoCo 模型。
由 `fullbody_mujoco_loadmodel.py` 迁移而来：actuator 映射表
（`ACTUATOR_TO_BVH_MAPPING`）与 `final_chain` 预构建原样保留，输入从
BVH 文件换成逐帧 channel，实时链路不再经过 `bvh_parser`。

> 细节以代码注释为准，本文只讲结构与关键约定。**关节旋转/角度对齐仍待调**
> （见 `todo.md` 明日任务），映射表中的 gain/sign/offset 尚未逐关节验证。

## 接口

```python
driver = MujocoDriver(
    model_path=None,                    # 默认 model/fullbody/mjcf/fullbody_mujoco_update.xml
    channel_layout=euler_converter.channel_layout,  # 必填
    use_viewer=True, tol=0.04, max_steps=100, score_thr=0.3)
steps = driver.update(channel, scores=scores_17, score_thr=args.score_thr)
driver.close()
```

- `compute_targets(channel)`：channel → 每个 actuator 的目标角（弧度），
  含 `offset`、度→弧度换算、`gain`/`sign`，并把 `|target| > π` 折回。
- `update(...)`：物理步进（settle 循环）直到所有**活跃**关节的 `qpos` 进入
  `tol`（rad）或达到 `max_steps`；返回步数。`scores=None` 时全部关节活跃
  （离线烟测用）。

## channel 语义

非根关节：`0=Zrotation, 1=Xrotation, 2=Yrotation`；根关节（Hips）前三个是
位置，映射原样使用（`lowerbody_up` 用 `channel[0]`、`lowerbody_roll` 用
`channel[2]`）。`_build_chain` 在初始化时一次性把
`actuator → (channel 槽位, qpos 索引)` 解析好；未在映射表内、无对应
`channel_layout` 项或找不到 `<actuator>_joint` 的 actuator 跳过。

## 低分冻结（score 过滤）

`update` 收到 `scores`（COCO-17）后，按 `JOINT_SCORE_DEPS` 判断每个 BVH
关节的欧拉角是否依赖了低分 COCO 点。依赖关系按 `pose2euler` 的实际计算
链来定，不是只看关节自身下标——例如 `RightLeg` 用踝的位置算角度，
`LeftArm` 用肘/腕，`Spine3` 用双肩，`Neck`/`Head` 用鼻子（COCO 0），
`Hips`/`Spine` 用髋/肩对。

- 任一依赖点分数 `< score_thr` → 该 actuator **冻结**：保持上一帧已下达的
  `ctrl`，且不参与收敛判定（不拖慢其他关节）。
- 全部冻结时直接返回 `0`，不做任何 `mj_step`。
- 首次出现即低分（尚无上一帧目标）时不写 `ctrl`，保持初始姿态。

## 离线烟测

```powershell
python mujoco_driver.py
```

用全零 header 构建退化 layout，依次驱动 4 个预置姿态（零位/左臂抬起/
右膝弯曲/回零），窗口保持打开按 `ESC` 退出。

## 依赖文件

- `euler_converter.py` — 提供 `channel` 与 `channel_layout`
- `model/fullbody/mjcf/fullbody_mujoco_update.xml` — 默认模型
- `bvh_skeleton/smartbody_skeleton.py` — 仅 `_default_channel_layout` 烟测用
