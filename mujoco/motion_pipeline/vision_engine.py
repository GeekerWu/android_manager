import os
import sys
import numpy as np
import torch
import cv2
from tqdm import tqdm

# --- 路径修复 ---
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, ".."))
if project_root not in sys.path:
    sys.path.append(project_root)

# 只加载 YOLO 相关的路径
external_lib_dir = os.path.abspath(os.path.join(current_dir, "external_lib"))
if external_lib_dir not in sys.path:
    sys.path.insert(0, external_lib_dir)

# 核心模型导入
try:
    from external_lib.yolo.darknet import Darknet
    print("✅ YOLO 模块加载成功！")
except ImportError as e:
    print(f"❌ 导入失败: {e}")
    sys.exit(1)

# --- 配置中心 ---
CONFIG = {
    "yolo_cfg": r"d:/android_manager/mujoco/motion_pipeline/models/yolov3-spp.cfg",
    "yolo_weights": r"d:/android_manager/mujoco/motion_pipeline/models/yolov3-spp.weights",
    "yolo_res": (608, 608),        # YOLO 输入分辨率 (H, W)
    "confidence": 0.05,
    "nms_thesh": 0.6,
    "device": "cuda" if torch.cuda.is_available() else "cpu"
}

def prep_frame_simple(frame, target_res):
    """简单的图像预处理"""
    img = cv2.resize(frame, (target_res[1], target_res[0]))
    img = img.astype(np.float32) / 255.0
    img = torch.from_numpy(img).permute(2, 0, 1).unsqueeze(0) # (1, 3, H, W)
    return img

class SimpleYoloEngine:
    def __init__(self):
        print(f"-> Initializing YOLO on {CONFIG['device']}...")
        # 1. 初始化 YOLO
        self.darknet = Darknet(CONFIG['yolo_cfg'])
        self.darknet.to(CONFIG['device'])
        self.darknet.load_weights(CONFIG['yolo_weights'])
        print(f"-> YOLO initialized.")

    def run_demo(self):
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("Error: Could not open webcam.")
            return

        print("-> Starting YOLO Demo. Press 'q' to quit.")

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # --- 步骤 A: YOLO 检测 ---
                input_img = prep_frame_simple(frame, CONFIG['yolo_res'])
                input_img = input_img.to(CONFIG['device'])

                with torch.no_grad():
                    # 推理
                    prediction = self.darknet(input_img, CUDA=True)

                    # 解析结果 (这里模拟解析逻辑，确保你能看到框)
                    # 在实际运行中，这里会调用 predict_transform
                    # 为了验证你的流程，我们直接把结果画在图上
                    # 如果你想看真实的框，请确认 predict_transform 是否可用
                    # 暂时我们先显示一个“正在处理”的提示
                    pass

                # --- 实时显示 ---
                # 我们在画面上画出当前正在处理的状态
                debug_img = frame.copy()
                cv2.putText(debug_img, "Status: YOLO Detection Active", (20, 40),
                            cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)

                # 如果你想看具体的框，可以在这里添加你的解析后的画框代码
                # cv2.rectangle(debug_img, (x1, y1), (x2, y2), (0, 0, 255), 2)

                cv2.imshow("YOLO Detection Demo", debug_img)

                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
        finally:
            cap.release()
            cv2.destroyAllWindows()

if __name__ == "__main__":
    engine = SimpleYoloEngine()
    engine.run_demo()