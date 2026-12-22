import torch
import numpy as np
import cv2
import threading
import queue
import time
from vision_engine import VisionEngine
from processor import DataProcessor

# --- 模拟 MuJoCo 仿真引擎 ---
class SimEngine:
    def __init__(self):
        self.running = True
        self.latest_euler = None
        self.qpos = None # 模拟 mj_data.qpos
        print("-> SimEngine initialized.")

    def run_loop(self, data_queue):
        """
        高频仿真线程 (500Hz+)。
        不断从 data_queue 获取最新的处理数据并更新仿真状态。
        """
        print("-> SimEngine loop started.")
        while self.running:
            try:
                # 非阻塞获取最新数据
                while not data_queue.empty():
                    self.latest_euler = data_queue.get_nowait()
                    if self.latest_euler is not None:
                        # 这里模拟更新 mj_data.qpos
                        # self.qpos = update_qpos(self.latest_euler)
                        pass
            except queue.Empty:
                pass

            # 模拟 mj_step
            # mj_step()
            time.sleep(0.002) # 模拟 500Hz 频率

        print("-> SimEngine loop stopped.")

# --- 主驱动程序 ---
def main():
    # 配置
    detector_name = 'alpha_pose'
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    checkpoint_path = None # 填入实际路径如 "joints_detectors/Alphapose/models/yolov3-spp.weights" (示例)

    # 初始化引擎
    # vision_engine 现在负责 2D -> 3D 推理
    vision_engine = VisionEngine(detector_name=detector_name, device=device, checkpoint_path=checkpoint_path)

    # 初始化处理器
    # processor 现在负责 3D -> 欧拉角映射 + 平滑
    processor = DataProcessor(
        mode='h36m',
        alpha=0.8,
        device=device
    )
    sim_engine = SimEngine()

    # 通信队列
    data_to_sim_queue = queue.Queue(maxsize=10)

    # 线程 A: 视觉采集与处理 (30 FPS)
    def vision_thread():
        print("-> Vision thread started.")
        # 模拟摄像头流
        while True:
            # 模拟获取图像
            dummy_frame = np.zeros((720, 1280, 3), dtype=np.uint8)

            # 1. 调用 vision_engine 获取 3D 关键点 (包含滑动窗口和 3D 推理)
            kpts_3d = vision_engine.process_frame_to_3d(dummy_frame)

            if kpts_3d is not None:
                # 2. 调用 processor 进行 3D -> 欧拉角映射 + 平滑
                processed_data = processor.process(kpts_3d)

                if processed_data is not None:
                    # 3. 发送给仿真线程
                    if not data_to_sim_queue.full():
                        data_to_sim_queue.put(processed_data)

            time.sleep(0.033) # 约 30 FPS

    # 线程 B: 仿真线程 (500 Hz)
    sim_thread = threading.Thread(target=sim_engine.run_loop, args=(data_to_sim_queue,))
    sim_thread.daemon = True
    sim_thread.start()

    # 启动视觉线程
    vision_thread_obj = threading.Thread(target=vision_thread)
    vision_thread_obj.daemon = True
    vision_thread_obj.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("-> Shutting down...")
        sim_engine.running = False

if __name__ == "__main__":
    main()
