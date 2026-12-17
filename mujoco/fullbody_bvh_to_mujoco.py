import numpy as np
import time
import mujoco
import mujoco.viewer
from bvh_parser import parse_bvh

# --- 1. 配置层 (Configuration) ---
# BVH_PATH = "bvhsource/alpha_pose_kunkun_cut.bvh"
# BVH_PATH = "bvhsource/alpha_pose_kunkun_cut_single.bvh"
BVH_PATH = "bvhsource/alpha_pose_test.bvh"
# BVH_PATH = "bvhsource/Untitled.bvh"

# BVH_PATH = "D:/android_manager/video_to_bvh/outputs/outputvideo/alpha_pose_test/bvh/alpha_pose_test.bvh"
# MODEL_PATH = "D:/android_manager/mujoco/model/robot_structure_real_size/mjcf/robot_structure_real_size.xml"
MODEL_PATH = "D:/android_manager/mujoco/model/fullbody/mjcf/fullbody_mujoco_update.xml"

# 初始映射：ACTUATOR_name -> (BVH_joint_name, channel_index（Zrotation 0，Xrotation 1，Yrotation 2）,gain(0-1),sign(1,-1))
# --- 开始调试文件: bvhsource/alpha_pose_kunkun_cut.bvh ---
# 找到关节: RightUpLeg
# 找到关节: RightLeg
# 找到关节: RightFoot
# 找到关节: LeftUpLeg
# 找到关节: LeftLeg
# 找到关节: LeftFoot
# 找到关节: Spine
# 找到关节: Spine3
# 找到关节: Neck
# 找到关节: LeftArm
# 找到关节: LeftForeArm
# 找到关节: LeftHand
# 找到关节: RightArm
# 找到关节: RightForeArm
# 找到关节: RightHand
# 常用角度对照表（供快速查阅）：

# ┌───────────────┬──────────────────────────┐
# │ 角度 (Degree) │      弧度 (Radian)       │
# ├───────────────┼──────────────────────────┤
# │ 0°            │ 0                        │
# ├───────────────┼──────────────────────────┤
# │ 30°           │ $\approx 0.5236$         │
# ├───────────────┼──────────────────────────┤
# │ 45°           │ $\approx 0.7854$         │
# ├───────────────┼──────────────────────────┤
# │ 60°           │ $\approx 1.0472$         │
# ├───────────────┼──────────────────────────┤
# │ 90°           │ $\pi / 2 \approx 1.5708$ │
# ├───────────────┼──────────────────────────┤
# │ 180°          │ $\pi \approx 3.1416$     │
# ├───────────────┼──────────────────────────┤
# │ 360°          │ $2\pi \approx 6.2832$    │
# └───────────────┴──────────────────────────┘
print("正在建立驱动器到BVH关节的映射...")
print("ACTUATOR_name -> (BVH_joint_name, channel_index（Zrotation：0，Xrotation：1，Yrotation：2）,gain(（动作幅度放大或缩小默认是1）range：0-1),sign(（动作翻转）case：1,-1)，offset(（初始动作偏移弧度）case：0-360))")
ACTUATOR_TO_BVH_MAPPING = {
    "right_leg_roll":       ("RightUpLeg",  0, 1,  1, 0  ),
    "right_leg_up":         ("RightUpLeg",  1, 1, -1, -20  ),
    "right_leg_outside":    ("RightUpLeg",  2, 1, -1, 0  ),
    "right_knee":           ("RightLeg",    1, 1, -1, 0  ),
    "right_lowerleg":       ("RightLeg",    2, 1,  1, 0  ),
    "right_ankle":          ("RightFoot",   2, 1, -1, 0  ),
    "right_foot":           ("RightFoot",   1, 1, -1, 0  ),
   
    "left_leg_roll":        ("LeftUpLeg",   0, 1,  1, 0  ),
    "left_leg_up":          ("LeftUpLeg",   1, 1,  1, 20  ),
    "left_leg_outside":     ("LeftUpLeg",   2, 1, -1, 0  ),
    "left_knee":            ("LeftLeg",     1, 1,  1, 0  ),
    "left_lowerleg":        ("LeftLeg",     2, 1,  -1, 0  ),
    "left_ankle":           ("LeftFoot",    2, 1, -1, 0  ),
    "left_foot":            ("LeftFoot",    1, 1,  1, 0  ),
   
    "lowerbody_up":         ("Hips",        0, 1, -1, 0  ),
    "lowerbody_roll":       ("Hips",        2, 1,  1, 0  ),
    "upbody_up":            ("Spine",       1, 1,  1, 0  ),
    "upbody_roll":          ("Spine",       0, 1,  1, 0  ),
    "upbody_rotation":      ("Spine",       2, 1,  1, 0  ),
    # "spine3_roll":        ("LeftFoot",    1, 1,  1, 0  ),
    "neck_roll":            ("Spine3",      0, 1,  1, 0  ),
    "neck_up":              ("Spine3",      1, 1,  1, 0  ),
    "neck_rotation":        ("Spine3",      2, 1,  1, 0  ),
    "head_up":              ("Neck",        0, 1,  1, 0  ),
   
    "left_shoulder_up":     ("LeftArm",     2, 1,  1, 180 ),
    "left_shoulder_roll":   ("LeftArm",     0, 1,  -1, -180  ),
    "left_arm":             ("LeftArm",     1, 1,  1, 0  ),
    "left_elbow":           ("LeftForeArm", 2, 1,  1, 0  ),
    "left_lower_arm":       ("LeftForeArm", 1, 1,  1, 0  ),
   
    "right_shoulder_up":    ("RightArm",    2, 1,  1, -180  ),
    "right_shoulder_roll":  ("RightArm",    0, 1,  -1, 180  ),
    "right_arm":            ("RightArm",    1, 1,  1,  0 ),
    "right_elbow":          ("RightForeArm",2, 1,  1, 0  ),
    "right_lower_arm":      ("RightForeArm",1, 1,  1, 0  )

}

UNIT_CONVERSION = np.pi / 180.0


def run_simulation(model, data, viewer):
    mujoco.mj_step(model, data)
    viewer.sync()
    time.sleep(0.001)
    return data


def main():
    # --- 2. 数据加载与初始化 ---
    root, joint_map, motion_data = parse_bvh(BVH_PATH)
    model = mujoco.MjModel.from_xml_path(MODEL_PATH)
    data = mujoco.MjData(model)

    # --- 3. 核心逻辑映射链条 ---
    # 我们预先处理好所有的“转换链条”，避免在循环里重复计算
    # 最终我们要得到一个：actuator_index -> (motion_data_start_index, channel_index) 的映射
    # print( model.actuator().type)
    actuator_names = [model.actuator(i).name for i in range(model.nactuator)]
    # print(f"模型中共有 {len(actuator_names)} 个驱动器 (Actuators): {actuator_names}")

    # 最终的执行链条：actuator_index -> (start_idx, channel_idx)
    final_chain = []

    # print(f"Type of model.joint: {type(model.joint)}")
    # print(f"Content of model.joint: {model.joint}")
    # 使用 model.nj 获取总关节数量，然后通过索引获取每一个 joint

    joint_names = [model.joint(i).name for i in range(model.njnt)]
    # print(f"模型中共有 {len(joint_names)} 个关节 (Joints): {joint_names}")

    joint_qpos_map = {}
    for i in range(model.njnt):
        j = model.joint(i)
        # print(f"Joint {i}: {j}")
        # print(f"Joint {i}: name={j.name}, qpos_idx={j.qpos_idx}")
        if j.name != '':  # 依然保留过滤空名字的逻辑
            joint_qpos_map[j.name] = j.qposadr[0].item()
            # print(f"Joint {i}: name={j.name}, qpos_idx={j.qposadr[0]}")

    # print(f"成功通过索引加载 {len(joint_qpos_map)} 个有效关节的 qpos 索引。")
    # print("模型中可用的关节名称如下：")
    # print(list(joint_qpos_map.keys()))

    for i, act_name in enumerate(actuator_names):
        if act_name in ACTUATOR_TO_BVH_MAPPING:
            bvh_joint_name, channel_idx, gain, sign ,offset = ACTUATOR_TO_BVH_MAPPING[act_name]
            mujoco_joint_name = act_name+"_joint"  # 假设你的 actuator 名称和 joint 名称有规律可循
            if bvh_joint_name in joint_map:
                # 这里完成了你说的：
                # 1. 根据配置映射得到 joint_map 中的 joint_obj
                # 2. 从 joint_obj 获取 motion_data_index
                start_idx = joint_map[bvh_joint_name]["data_index"]

                # 3. 获取 qpos_idx
                # print(f"正在查找mujoco关节 '{mujoco_joint_name}' 的 qpos 索引...")
                qpos_idx = joint_qpos_map.get(mujoco_joint_name, -1)
                # print(f"Actuator '{act_name}' 映射到 BVH 关节 '{bvh_joint_name}'，motion_data_index: {start_idx}, channel_index: {channel_idx}, qpos_idx: {qpos_idx}, gain: {gain}, sign: {sign}")
                final_chain.append({
                    "act_idx": i,
                    "start_idx": start_idx,
                    "channel_idx": channel_idx,
                    "gain": gain,
                    "sign": sign,
                    "qpos_idx": qpos_idx,  # <--- 这一步就完成了所有工作
                    "joint_name": mujoco_joint_name,  # <--- 把名字存进去
                    "offset": offset  # <--- 把偏移量存进去
                })

    # print(f"已建立 {len(final_chain)} 条完整的控制链条。")

    # --- 仿真循环 ---
          # --- 仿真循环 ---
    with mujoco.viewer.launch_passive(model, data) as viewer:
        while viewer.is_running():
            # for f in range(len(motion_data)):
            for f in range(35, 580):
            # for f in range(95, 130):
            # for f in [190]:
                print(f"正在处理第 {f} 帧...")
                # 1. 首先，计算这一帧所有关节的目标位置
                # 我们用一个列表来存储，因为 final_chain 的顺序是固定的
                frame_targets = []
                # print(len(final_chain))
                for chain in final_chain:
                    raw_angle = motion_data[f][chain["start_idx"] +
                                               chain["channel_idx"]]
                    # print(f"第 {f} 帧，关节 '{actuator_names[chain['act_idx']]}' 的原始角度: {raw_angle:.6f} 度+偏移量 {chain['offset']} 度")
                    target_pos = ((raw_angle + chain["offset"])  * UNIT_CONVERSION) * chain["gain"] * chain["sign"]
                    while abs(target_pos) > np.pi:
                        if target_pos > np.pi:
                            target_pos -= np.pi
                        elif target_pos < -np.pi:
                            target_pos += np.pi
                    # data.ctrl[chain["act_idx"]] = target_pos
                    frame_targets.append(target_pos)

                # 2. 进入同步循环：只要有任何一个关节没到位，就一直物理步进
                steps_count = 0
                max_steps = 50  # 安全阀
                check_step = 0  # 检查步长
                activate_list = [
                    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 
                    14,15, 16, 17, 18, 19, 20, 21, 22, 
                    23, 24, 25, 26, 27, 
                    28, 29, 30, 31, 32
                ]  # 激活的关节索引列表
                while True:
                    all_reached = True
                    
                    # 检查所有关节是否达标
                    for i, chain in enumerate(final_chain):
                        current_pos = data.qpos[chain["qpos_idx"]]
                        target_pos = frame_targets[i]  # 这里用索引 i 来匹配对应的目标值
                        # print(f"第 {f} 帧，第 {i} 个关节 关节 '{chain['joint_name']}': 当前 {current_pos:.6f}, 目标 {target_pos:.6f}")
                        # if actuator_names[chain['act_idx']] == "right_shoulder_roll":
                        #     curr_angle=motion_data[f][chain["start_idx"]+chain["channel_idx"]]
                        #     curr_angle1=motion_data[f][chain["start_idx"]+chain["channel_idx"]+1]
                        #     curr_angle2=motion_data[f][chain["start_idx"]+chain["channel_idx"]+2]
                        #     print(f"第 {f} 帧，第 {i} 个关节 关节 '{chain['joint_name'],actuator_names[chain['act_idx']]}{curr_angle},{chain["offset"]},{curr_angle1,curr_angle2}: 当前 {current_pos:.6f}, 目标 {target_pos:.6f}")
                

                        if i in activate_list:
                            # 360度 约为 6.283185307179586，0.02弧度约为1.146度，足够精确 将偏差调整为 1度角度 约为0.01745弧度
                            if abs(current_pos - target_pos) > 0.04:
                                
                                all_reached = False
                                pass
                            else:
                                # 检查特定的关节之后打印线管参数   
                                # if actuator_names[chain['act_idx']] == "lowerbody_up":
                                #     curr_angle=motion_data[f][chain["start_idx"]+chain["channel_idx"]]
                                #     curr_angle1=motion_data[f][chain["start_idx"]+chain["channel_idx"]+1]
                                #     curr_angle2=motion_data[f][chain["start_idx"]+chain["channel_idx"]+2]
                                #     print(f"第 {f} 帧，第 {i} 个关节 关节 '{chain['joint_name']}'已到位{curr_angle},{curr_angle1,curr_angle2}: 当前 {current_pos:.6f}, 目标 {target_pos:.6f}")
                                pass
                       
                    if all_reached:
                        # print(f"第 {f} 帧所有关节已到位，执行了 {steps_count} 步物理步进。")
                        steps_count = 0
                        break
                    if steps_count >= max_steps:
                        # print(f"第 {f} 帧{chain['joint_name']}未能在 {max_steps} 步内到位，强制退出同步循环。")
                        # if actuator_names[chain['act_idx']] == "left_knee":
                        #     curr_angle=motion_data[f][chain["start_idx"]+chain["channel_idx"]]
                        #     curr_angle1=motion_data[f][chain["start_idx"]+chain["channel_idx"]+1]
                        #     curr_angle2=motion_data[f][chain["start_idx"]+chain["channel_idx"]+2]
                        #     print(
                        #         f"驱动器 '{actuator_names[chain['act_idx']]}' (关节 '{chain['joint_name']}') 未到位{curr_angle},{curr_angle1,curr_angle2} 第 {i} 个关节: 当前 {current_pos:.6f}, 目标 {target_pos:.6f} ,插值 {abs(current_pos - target_pos)}")
                            
                        break

                    # 【核心下发】每一步都更新下一次目标位置
                    for i, chain in enumerate(final_chain):
                        if i in activate_list:
                            # print(f"第 {f} 帧，i :'{i}'驱动器 '{actuator_names[chain['act_idx']]}' (关节 '{chain['joint_name']}') 下发目标位置: {frame_targets[i]:.6f}")
                            data.ctrl[chain["act_idx"]] = frame_targets[i]
                    steps_count += 1
                    # 执行物理步进
                    mujoco.mj_step(model, data)
                    viewer.sync()
                    sleeptime=0.001 # 让系统有时间处理
                    time.sleep(sleeptime)
                print(f"处理完成 {f} 帧..{sleeptime}秒后继续下一帧")
                time.sleep(sleeptime)  # 让系统有时间处理

            mujoco.mj_step(model, data)
            viewer.sync()
            time.sleep(0.001)


if __name__ == "__main__":
    main()
