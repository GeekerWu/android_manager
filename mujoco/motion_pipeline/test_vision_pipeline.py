import sys
import os
import cv2
import numpy as np
import torch
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
from vision_engine import VisionEngine

# 动态修复路径
alpha_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "joints_detectors", "Alphapose"))
if alpha_path not in sys.path:
    sys.path.append(alpha_path)

hrnet_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "joints_detectors", "hrnet"))
if hrnet_path not in sys.path:
    sys.path.append(hrnet_path)

def test_vision_pipeline(source=0):
    """
    独立的视觉流水线测试脚本。
    用于验证 vision_engine 的 2D -> 3D 推理功能。
    """
    # 初始化引擎
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    # 注意：这里不需要传 checkpoint_path，除非你想加载特定权重进行测试
    engine = VisionEngine(detector_name='alpha_pose', device=device)

    # 初始化摄像头
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        print(f"Error: Could not open camera source {source}")
        return

    # 获取摄像头属性
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)

    print(f"Testing vision engine (2D->3D) on local camera: {source} ({width}x{height} @ {fps} FPS)")
    print(f"Using device: {device}")

    # 初始化 Matplotlib 3D 绘图
    plt.ion()
    fig = plt.figure(figsize=(10, 5))
    ax = fig.add_subplot(111, projection='3d')
    ax.set_title("Real-time 3D Keypoints (Vision Engine Output)")
    plt.pause(0.1)

    frame_count = 0
    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            # 调用 vision_engine 处理当前帧
            # 注意：现在直接传入 source 索引即可
            res = engine.process_frame_to_3d(frame, identifier=str(source))

            if res is not None:
                kpts_3d, kpts_2d = res
                # 在图像上绘制 2D 关键点 (绿色)
                for pt in kpts_2d:
                    cv2.circle(frame, tuple(pt.astype(int)), 3, (0, 255, 0), -1)

                # 绘制 3D 点云
                ax.clear()
                ax.scatter(kpts_3d[:, 0], kpts_3d[:, 1], kpts_3d[:, 2], c='r', s=20)

                # 设置坐标轴范围
                ax.set_xlim([-5, 5])
                ax.set_ylim([-5, 5])
                ax.set_zlim([-5, 5])
                ax.set_xlabel('X')
                ax.set_ylabel('Y')
                ax.set_zlabel('Z')
                plt.draw()
                plt.pause(0.001)

            # 每 10 帧显示一次 CV2 窗口
            if frame_count % 10 == 0:
                cv2.imshow("Vision Test - Live Camera", frame)

            frame_count += 1
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

    finally:
        cap.release()
        cv2.destroyAllWindows()
        plt.close()
        print("Test completed.")

if __name__ == "__main__":
    # 启动本地摄像头测试
    # 确保输入的 source 是正确的摄像头索引
    test_vision_pipeline(source=0)
