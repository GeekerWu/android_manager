import cv2
import numpy as np
import torch
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
from vision_engine import VisionEngine
import os

def test_vision_pipeline(video_path, detector_name='alpha_pose'):
    # 创建输出目录
    output_dir = "outputs/vision_test_results"
    os.makedirs(output_dir, exist_ok=True)

    # 初始化引擎
    # 注意：这里假设模型已经正确加载，如果需要 GPU 可修改 device
    engine = VisionEngine(detector_name=detector_name, device='cpu') # 演示用CPU，如有GPU可改为'cuda'

    # 初始化视频捕获
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"Error: Could not open video {video_path}")
        return

    # 获取视频属性
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    
    print(f"Testing video: {video_path} ({width}x{height} @ {fps} FPS)")

    # 初始化 Matplotlib 3D 绘图
    plt.ion()  # 开启交互模式
    fig = plt.figure(figsize=(10, 5))
    ax = fig.add_subplot(111, projection='3d')
    ax.set_title("Real-time 3D Keypoints")
    plt.pause(0.1)

    frame_count = 0
    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            # 1. 调用 vision_engine 推理
            # engine.process_frame_to_3d 返回 (Frames, Joints, 3) 的 numpy 数组
            kpts_3d = engine.process_frame_to_3d(frame, video_path)

            if kpts_3d is not None:
                # 获取最新的一帧 (最后一维是坐标)
                current_kpts = kpts_3d[-1] # Shape: (17, 3)

                # --- 视觉验证 A: 左侧窗口 (CV2) ---
                # 我们直接在当前帧上画出 2D 点（这里简单演示，实际可以用引擎里的点）
                # 因为 vision_engine 内部已经做了 2D 检测，我们可以稍微修改引擎或者直接用它产生的 2D 结果
                # 这里为了简洁，我们先只看 3D 的对齐情况
                
                # --- 视觉验证 B: 右侧窗口 (Matplotlib 3D) ---
                ax.clear()
                # 绘制 3D 点
                ax.scatter(current_kpts[:, 0], current_kpts[:, 1], current_kpts[:, 2], c='r', s=20)
                # 设置坐标轴范围（根据 STREAMING_PLAN.md 的规范，通常在 -5 到 5 之间）
                ax.set_xlim([-5, 5])
                ax.set_ylim([-5, 5])
                ax.set_zlim([-5, 5])
                ax.set_xlabel('X')
                ax.set_ylabel('Y')
                ax.set_zlabel('Z')
                plt.draw()
                plt.pause(0.001)

            # 每 30 帧显示一次 CV2 窗口（避免过多弹出）
            if frame_count % 30 == 0:
                cv2.imshow("Vision Test - 2D/3D Overlay", frame)
            
            frame_count += 1
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

    finally:
        cap.release()
        cv2.destroyAllWindows()
        plt.close()
        print("Test completed.")

if __name__ == "__main__":
    # 请确保路径正确。如果没有视频文件，可以先放一个测试视频进去
    test_video = "outputs/inputvideo/test.mp4" 
    
    # 如果文件不存在，提示用户
    if not os.path.exists(test_video):
        print(f"Warning: {test_video} not found. Please place a video file there.")
    else:
        test_vision_pipeline(test_video)
