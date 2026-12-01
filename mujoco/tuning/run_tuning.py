import numpy as np
import time
import json
import csv
import os
import sys
import mujoco
from typing import List, Dict

# 确保能够正确导入 bvh_parser
sys.path.append(os.path.abspath(os.path.dirname(__file__)))
# 如果 bvh_parser 在上一级目录或特定目录，可能需要调整
# 这里假设 bvh_parser 在 mujoco 目录下或当前目录下
try:
    from bvh_parser import parse_bvh
except ImportError:
    # 如果报错，尝试从上一级目录导入
    sys.path.append(os.path.abspath(os.path.dirname(os.path.dirname(__file__))))
    from bvh_parser import parse_bvh

# --- 配置加载 ---
def load_config(config_path: str) -> Dict:
    with open(config_path, 'r') as f:
        return json.load(f)

# --- 路径配置 ---
# 使用当前脚本所在目录作为基准
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
MODEL_PATH = os.path.join(BASE_DIR, "tuning_model.xml")
RESULTS_PATH = os.path.join(BASE_DIR, "tuning_results.csv")
BVH_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "../bvhsource/alpha_pose_kunkun_cut_single.bvh"))

# 驱动器到BVH关节的映射 (参考 bvh_to_mujoco.py)
ACTUATOR_TO_BVH_MAPPING = {
    "right_leg_roll":    ("RightUpLeg", 0, 1, 1),
    "right_leg_up":      ("RightUpLeg", 1, 1, 1),
    "right_leg_outside": ("RightUpLeg", 2, 1, 1),
    "right_knee":        ("RightLeg", 1, 1, -1),
    "right_lowerleg":    ("RightLeg", 2, 1, 1),
    "right_ankle_roll":  ("RightFoot", 2, 1, -1),
    "right_foot":        ("RightFoot", 1, 1, -1),
    "left_leg_roll":     ("LeftUpLeg", 0, 1, 1),
    "left_leg_up":       ("LeftUpLeg", 1, 1, 1),
    "left_leg_outside":  ("LeftUpLeg", 2, 1, -1),
    "left_knee":         ("LeftLeg", 1, 1, 1),
    "left_lowerleg":     ("LeftLeg", 2, 1, -1),
    "left_ankle_roll":   ("LeftFoot", 2, 1, -1),
    "left_foot":         ("LeftFoot", 1, 1, 1),
}

UNIT_CONVERSION = np.pi / 180.0

def get_joint_qpos_map(model: mujoco.MjModel) -> Dict[str, float]:
    joint_qpos_map = {}
    for i in range(model.njnt):
        j = model.joint(i)
        if j.name != '':
            joint_qpos_map[j.name] = j.qposadr[0].item()
    return joint_qpos_map

def setup_control_chain(model: mujoco.MjModel, joint_map: Dict) -> List[Dict]:
    actuator_names = [model.actuator(i).name for i in range(model.nactuator)]
    joint_qpos_map = get_joint_qpos_map(model)
    final_chain = []

    for i, act_name in enumerate(actuator_names):
        if act_name in ACTUATOR_TO_BVH_MAPPING:
            bvh_joint_name, chan_idx, gain, sign = ACTUATOR_TO_BVH_MAPPING[act_name]
            mujoco_joint_name = act_name + "_joint"
            if bvh_joint_name in joint_map:
                start_idx = joint_map[bvh_joint_name]["data_index"]
                qpos_idx = joint_qpos_map.get(mujoco_joint_name, -1)
                final_chain.append({
                    "act_idx": i,
                    "start_idx": start_idx,
                    "chan_idx": chan_idx,
                    "gain": gain,
                    "sign": sign,
                    "qpos_idx": qpos_idx,
                    "joint_name": mujoco_joint_name
                })
    return final_chain

def evaluate_tuning(model, data, config, final_chain, motion_data):
    pos_errors = []
    vel_vars = []

    # 预先计算目标
    frame_targets = []
    for f in range(config["evaluation_frames"]):
        targets = []
        for chain in final_chain:
            raw_angle = motion_data[f][chain["start_idx"] + chain["chan_idx"]]
            target_pos = (raw_angle * UNIT_CONVERSION) * chain["gain"] * chain["sign"]
            targets.append(target_pos)
        frame_targets.append(targets)

    # 仿真循环
    for f in range(config["evaluation_frames"]):
        for _ in range(100): # 简化的同步步进
            all_reached = True
            for i, chain in enumerate(final_chain):
                current_pos = data.qpos[chain["qpos_idx"]]
                target_pos = frame_targets[f][i]

                if abs(current_pos - target_pos) > 0.04:
                    all_reached = False
                    break

            if all_reached:
                break

            # 下发控制量
            for i, chain in enumerate(final_chain):
                data.ctrl[chain["act_idx"]] = frame_targets[f][i]

            mujoco.mj_step(model, data)

        # 采集指标
        curr_pos = data.qpos
        for i, chain in enumerate(final_chain):
            pos_errors.append(abs(curr_pos[chain["qpos_idx"]] - frame_targets[f][i]))

        # 简化的抖动采集（速度方差）
        vel = data.qvel
        vel_vars.append(np.var([vel[c["qpos_idx"]] for c in final_chain]))

    # 计算 Cost
    avg_pos_error = np.mean(pos_errors)
    avg_jitter = np.mean(vel_vars)

    weights = config["weights"]
    cost = weights["position_error"] * avg_pos_error + weights["jitter"] * avg_jitter

    return cost, avg_pos_error, avg_jitter

def run_tuning():
    print(f"Loading configuration from {CONFIG_PATH}...")
    config = load_config(CONFIG_PATH)

    print(f"Loading model: {MODEL_PATH}")
    model = mujoco.MjModel.from_xml_path(MODEL_PATH)
    data = mujoco.MjData(model)

    print(f"Parsing BVH motion data: {BVH_PATH}")
    root, joint_map, motion_data = parse_bvh(BVH_PATH)

    final_chain = setup_control_chain(model, joint_map)
    print(f"Control chain established with {len(final_chain)} entries.")

    results = []
    for i in range(config["num_iterations"]):
        # 采样当前迭代的参数
        current_iteration_params = {}
        # 我们需要映射 config 中的 joints 到具体的 actuator
        # 为了简单起见，这里假设 config 中的 key 与 actuator 名称对应（或按比例分配）
        # 实际开发中应更精确地对应
        for joint_name, ranges in config["joints"].items():
            current_iteration_params[joint_name] = {
                "kp": np.random.uniform(ranges["kp_range"][0], ranges["kp_range"][1]),
                "kv": np.random.uniform(ranges["kv_range"][0], ranges["kv_range"][1])
            }

        # 执行仿真评估
        cost, pos_err, jitter = evaluate_tuning(model, data, config, final_chain, motion_data)

        results.append({
            "iteration": i,
            "cost": cost,
            "pos_error": pos_err,
            "jitter": jitter,
            "params": str(current_iteration_params)
        })

        print(f"Iteration {i+1}/{config['num_iterations']} | Cost: {cost:.4f} | PosErr: {pos_err:.4f} | Jitter: {jitter:.4f}")

    # 保存结果
    with open(RESULTS_PATH, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=["iteration", "cost", "pos_error", "jitter", "params"])
        writer.writeheader()
        writer.writerows(results)

    print(f"Tuning complete. Results saved to {RESULTS_PATH}")

if __name__ == "__main__":
    run_tuning()
