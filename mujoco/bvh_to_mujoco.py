import numpy as np
import time
import mujoco
import mujoco.viewer
from bvh_parser import parse_bvh

# --- 1. 配置层 (Configuration) ---
BVH_PATH = "bvhsource/alpha_pose_kunkun_cut.bvh"
MODEL_PATH = "D:/android_manager/mujoco/model/robot_structure_real_size/mjcf/robot_structure_real_size.xml"

# 初始映射：ACTUATOR_name -> (BVH_joint_name, channel_index)
ACTUATOR_TO_BVH_MAPPING = {
    "right_leg_roll":    ("RightUpLeg", 0),
    "right_leg_up":      ("RightUpLeg", 1),
    "right_leg_outside": ("RightUpLeg", 2),
    "right_knee":        ("RightLeg", 0),
    "right_lowerleg":    ("RightLeg", 1),
    "right_ankle_roll":  ("RightFoot", 0),
    "right_foot":        ("RightFoot", 1),
    "left_leg_roll":     ("LeftUpLeg", 0),
    "left_leg_up":       ("LeftUpLeg", 1),
    "left_leg_outside":  ("LeftUpLeg", 2),
    "left_knee":         ("LeftLeg", 0),
    "left_lowerleg":     ("LeftLeg", 1),
    "left_ankle_roll":   ("LeftFoot", 0),
    "left_foot":         ("LeftFoot", 1),
}

UNIT_CONVERSION = np.pi / 180.0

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

    # 最终的执行链条：actuator_index -> (start_idx, channel_idx)
    final_chain = []

    for i, act_name in enumerate(actuator_names):
        if act_name in ACTUATOR_TO_BVH_MAPPING:
            bvh_joint_name, chan_idx = ACTUATOR_TO_BVH_MAPPING[act_name]
            if bvh_joint_name in joint_map:
                # 这里完成了你说的：
                # 1. 根据配置映射得到 joint_map 中的 joint_obj
                # 2. 从 joint_obj 获取 motion_data_index
                start_idx = joint_map[bvh_joint_name]["data_index"]
                final_chain.append({
                    "act_idx": i,
                    "start_idx": start_idx,
                    "chan_idx": chan_idx
                })

    print(f"已建立 {len(final_chain)} 条完整的控制链条。")

    # --- 4. 仿真循环 ---
    with mujoco.viewer.launch_passive(model, data) as viewer:
        for f in range(len(motion_data)):
            # 这里就是你说的最终下发逻辑
            for chain in final_chain:
                # A. 根据 motion_data_index 获取转动角度
                raw_angle = motion_data[f][chain["start_idx"] + chain["chan_idx"]]

                # B. 转换成弧度 (你的第三步)
                target_radian = raw_angle * UNIT_CONVERSION

                # C. 下发到对应的 actuator_index (你的最后一步)
                # 这里不需要任何额外的角度计算，因为所有转换逻辑都在“链条”里处理好了
                data.ctrl[chain["act_idx"]] = target_radian

            # 物理步进
            mujoco.mj_step(model, data)
            viewer.sync()
            time.sleep(0.001)

if __name__ == "__main__":
    main()