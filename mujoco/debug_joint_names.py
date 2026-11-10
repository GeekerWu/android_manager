import numpy as np
from bvh_parser import parse_bvh

# --- 每个关节的 Channels 详情 ---
# - Hips: ['Xposition', 'Yposition', 'Zposition', 'Zrotation', 'Xrotation', 'Yrotation']
# - LeftArm: ['Zrotation', 'Xrotation', 'Yrotation']
# - LeftFoot: ['Zrotation', 'Xrotation', 'Yrotation']
# - LeftFoot_EndSite: []
# - LeftForeArm: ['Zrotation', 'Xrotation', 'Yrotation']
# - LeftHand: ['Zrotation', 'Xrotation', 'Yrotation']
# - LeftHand_EndSite: []
# - LeftLeg: ['Zrotation', 'Xrotation', 'Yrotation']
# - LeftUpLeg: ['Zrotation', 'Xrotation', 'Yrotation']
# - Neck: ['Zrotation', 'Xrotation', 'Yrotation']
# - Neck_EndSite: []
# - RightArm: ['Zrotation', 'Xrotation', 'Yrotation']
# - RightFoot: ['Zrotation', 'Xrotation', 'Yrotation']
# - RightFoot_EndSite: []
# - RightForeArm: ['Zrotation', 'Xrotation', 'Yrotation']
# - RightHand: ['Zrotation', 'Xrotation', 'Yrotation']
# - RightHand_EndSite: []
# - RightLeg: ['Zrotation', 'Xrotation', 'Yrotation']
# - RightUpLeg: ['Zrotation', 'Xrotation', 'Yrotation']
# - Spine: ['Zrotation', 'Xrotation', 'Yrotation']
# - Spine3: ['Zrotation', 'Xrotation', 'Yrotation']

# BVH 文件路径
BVH_PATH = "bvhsource/alpha_pose_kunkun_cut.bvh"

def main():
    print(f"--- 正在解析 BVH 文件: {BVH_PATH} ---")
    try:
        root, joint_map, motion_data = parse_bvh(BVH_PATH)
        print(f"✅ BVH 解析成功。")
        print(f"总关节数: {len(joint_map)}")
        print("\n--- 所有的 Joint 名称列表 (这是 BVH 文件中存在的原始名称) ---")
        # 排序打印，方便查看
        for name in sorted(joint_map.keys()):
            print(f"- {name}")

        # 顺便打印一下每个关节的 channels，方便后续确定索引
        print("\n--- 每个关节的 Channels 详情 ---")
        for name in sorted(joint_map.keys()):
            channels = joint_map[name]["channels"]
            print(f"- {name}: {channels}")

    except Exception as e:
        print(f"❌ 解析失败: {e}")

if __name__ == "__main__":
    main()
