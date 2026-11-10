from bvh_parser import parse_bvh
import numpy as np
from scipy.spatial.transform import Rotation as R
import os

# --- 配置区域 ---

# 这里是核心：显式定义每个关节对应的三个计算点。
# 这样可以确保计算出来的角度与你提供的物理位置完全对齐。
JOINT_TO_POINTS_MAP = {
    "Spine": ("Hips", "Spine", "Spine3"),
    "Chest": ("Spine", "Spine3", "Neck"),
    "Neck": ("Spine3", "Neck", "Neck_EndSite"),
    "RightShoulder": ("Spine3", "RightArm", "RightForeArm"),
    "LeftShoulder": ("Spine3", "LeftArm", "LeftForeArm"),
    "RightElbow": ("RightArm", "RightForeArm", "RightHand"),
    "LeftElbow": ("LeftArm", "LeftForeArm", "LeftHand"),
    "RightWrist": ("RightForeArm", "RightHand", "RightHand_EndSite"),
    "LeftWrist": ("LeftForeArm", "LeftHand", "LeftHand_EndSite"),
    "RightHip": ("Hips", "RightUpLeg", "RightLeg"),
    "LeftHip": ("Hips", "LeftUpLeg", "LeftLeg"),
    "RightKnee": ("RightUpLeg", "RightLeg", "RightFoot"),
    "LeftKnee": ("LeftUpLeg", "LeftLeg", "LeftFoot"),
    "RightAnkle": ("RightLeg", "RightFoot", "RightFoot_EndSite"),
    "LeftAnkle": ("LeftLeg", "LeftFoot", "LeftFoot_EndSite"),
}

def calculate_angle(p1, p2, p3):
    v1 = p1 - p2
    v2 = p3 - p2
    norm1 = np.linalg.norm(v1)
    norm2 = np.linalg.norm(v2)
    if norm1 < 1e-6 or norm2 < 1e-6: return 0.0
    cosine_angle = np.dot(v1, v2) / (norm1 * norm2)
    cosine_angle = np.clip(cosine_angle, -1.0, 1.0)
    return np.degrees(np.arccos(cosine_angle))

def main():
    # 注意：请确保路径正确
    bvh_path = "bvhsource/alpha_pose_kunkun_cut.bvh"
    if not os.path.exists(bvh_path):
        print(f"文件未找到: {bvh_path}")
        return

    print(f"正在加载 {bvh_path}...")
    root, joint_map, motion_data = parse_bvh(bvh_path)

    if not motion_data:
        print("在文件中未发现运动数据。")
        return

    num_frames = len(motion_data)
    print(f"识别到 {num_frames} 帧动画。总识别关节数: {len(joint_map)}")
    if root:
        print(f"识别到的根节点为: {root['name']}")
    else:
        print("未能识别到根节点。")
    print(f"识别到的所有关节: {list(joint_map.keys())}")

    global_positions = {name: np.zeros((num_frames, 3)) for name in joint_map}

    print("正在计算全局变换...")
    if root:
        for f in range(num_frames):
            # 使用 BFS 确保正确计算父节点到子节点的变换
            stack = [(root, np.zeros(3), R.identity())]
            while stack:
                curr, p_pos, p_rot = stack.pop(0)

                start_idx = curr["data_index"]
                channels = curr["channels"]
                rot_vals = []
                rot_indices = [idx for idx, c in enumerate(channels) if "rotation" in c.lower()]

                if rot_indices:
                    rot_vals = [motion_data[f][start_idx + i] for i in rot_indices]
                else:
                    num_vals = min(len(channels), 4)
                    if num_vals >= 3:
                        rot_vals = [motion_data[f][start_idx + i] for i in range(num_vals)]
                    else:
                        rot_vals = []

                if len(rot_vals) == 3:
                    curr_rot = R.from_euler('xyz', rot_vals)
                elif len(rot_vals) == 4:
                    if abs(rot_vals[0]) > 1.0:
                        curr_rot = R.from_quat([rot_vals[1], rot_vals[2], rot_vals[3], rot_vals[0]])
                    else:
                        curr_rot = R.from_quat(rot_vals)
                else:
                    curr_rot = R.identity()

                local_offset_rotated = p_rot.apply(curr["offset"])
                current_pos = p_pos + local_offset_rotated
                global_positions[curr["name"]][f] = current_pos

                combined_rot = p_rot * curr_rot
                for child in curr["children"]:
                    stack.append((child, current_pos, combined_rot))
    else:
        print("警告: 由于没有根节点，无法计算全局坐标。")

    print("-" * 30)
    print("正在按照 JOINT_TO_POINTS_MAP 计算所有角度...")

    # 遍历所有定义的关节进行计算
    for joint_name, points in JOINT_TO_POINTS_MAP.items():
        p1_name, p2_name, p3_name = points

        if all(p in global_positions for p in points):
            # 计算该关节所有帧的角度
            angles = []
            for f in range(num_frames):
                angle = calculate_angle(
                    global_positions[p1_name][f],
                    global_positions[p2_name][f],
                    global_positions[p3_name][f]
                )
                angles.append(angle)

            print(f"\n关节: {joint_name} ({p1_name} -> {p2_name} -> {p3_name})")
            # 打印前 3 帧数据用于核对
            for f in range(min(17, num_frames)):
                print(f"  Frame {f:03d}: {angles[f]:6.2f}° | {p1_name}: {global_positions[p1_name][f]}")
                print(f"                | {p2_name}: {global_positions[p2_name][f]}")
                print(f"                | {p3_name}: {global_positions[p3_name][f]}")
        else:
            missing = [p for p in points if p not in global_positions]
            print(f"警告: 关节 {joint_name} 计算失败，缺失点: {missing}")

if __name__ == "__main__":
    main()