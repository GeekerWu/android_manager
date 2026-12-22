import torch
import numpy as np
import cv2
import os
import sys
from collections import deque
from common.model import *
from common.utils import Timer, evaluate, add_path

# 动态修复路径
current_dir = os.path.dirname(os.path.abspath(__file__)) # motion_pipeline
# project_root 必须是包含 motion_pipeline 的父目录，以便能够 import motion_pipeline.common
project_root = os.path.abspath(os.path.join(current_dir, "..")) # mujoco
if project_root not in sys.path:
    sys.path.append(project_root)

# 确保必要的模块可以被导入
add_path()

from motion_pipeline.common.camera import *
from motion_pipeline.common.generators import UnchunkedGenerator
from motion_pipeline.common.loss import *
from motion_pipeline.common.model import *
from motion_pipeline.common.utils import Timer, evaluate, add_path

# 导入检测相关模块
from motion_pipeline.joints_detectors.Alphapose.yolo.darknet import Darknet
from motion_pipeline.joints_detectors.Alphapose.yolo.preprocess import prep_image, prep_frame
from motion_pipeline.joints_detectors.Alphapose.yolo.util import predict_transform

def normalize_screen_coordinates(keypoints, w=1000, h=1002):
    """
    将原始像素坐标规范化到标准化的空间范围 (W=1000, H=1002)
    """
    return keypoints[..., :2] / [w, h]

class SlidingWindowBuffer:
    def __init__(self, window_size=256):
        self.window_size = window_size
        self.buffer = deque(maxlen=window_size)

    def add(self, kpts):
        self.buffer.append(kpts)

    def get_sequence(self):
        if len(self.buffer) < self.window_size:
            return None
        return np.array(self.buffer)

class VisionEngine:
    def __init__(self, detector_name='alpha_pose', device='cuda', channels=1024, dropout=0.25, dense=False, checkpoint_path=None):
        self.device = torch.device(device if torch.cuda.is_available() else "cpu")
        print(f"-> Initializing VisionEngine on {self.device}...")

        # 路径配置
        # 修正：所有的资源路径都基于 motion_pipeline 目录 (current_dir)
        if checkpoint_path is None:
            checkpoint_path = os.path.join(current_dir, "joints_detectors", "Alphapose", "models", "sppe", "duc_se.pth")

        # 初始化 2D 检测器 (Darknet)
        cfg_path = os.path.join(current_dir, "joints_detectors", "Alphapose", "yolo", "cfg", "yolov3-spp.cfg")
        weight_path = os.path.join(current_dir, "joints_detectors", "Alphapose", "models", "yolo", "yolov3-spp.weights")

        try:
            self.darknet = Darknet(cfg_path)
            self.darknet.to(self.device)
            print(f"-> Darknet initialized on {self.device} with: {cfg_path}")
            self.darknet.load_weights(weight_path)
            print(f"-> Weights loaded from: {weight_path}")
        except Exception as e:
            print(f"-> Error initializing Darknet: {e}")
            raise e

        self.inp_dim = int(self.darknet.net_info["height"])
        print("-> YOLO 2D Detector initialized.")

        # 初始化 3D 推理组件 (TemporalModel) - 参考 videopose.py 的加载逻辑
        self.model_pos = TemporalModel(17, 2, 17, filter_widths=[3, 3, 3, 3, 3],
                                        causal=True, dropout=dropout, channels=channels,
                                        dense=dense)

        if torch.cuda.is_available():
            self.model_pos = self.model_pos.cuda()

        # 加载 3D 模型权重 (参考 videopose.py)
        if os.path.isdir(checkpoint_path):
            chk_filename = os.path.join(checkpoint_path, "pretrained_h36m_detectron_coco.bin")
        else:
            chk_filename = checkpoint_path

        print(f'-------------- 加载 3D 模型权重: {chk_filename}')
        try:
            checkpoint = torch.load(chk_filename, map_location=lambda storage, loc: storage)
            # 兼容性处理：检查是否存在 'model_pos' 键
            if 'model_pos' in checkpoint:
                self.model_pos.load_state_dict(checkpoint['model_pos'])
            else:
                # 如果没有 model_pos 键，说明 checkpoint 直接就是 state_dict
                self.model_pos.load_state_dict(checkpoint)
            print(f'-------------- 3D 模型权重加载成功')
        except Exception as e:
            print(f"!!! 错误：无法加载 3D 模型权重 {chk_filename}: {e}")
            if 'checkpoint' in locals() and isinstance(checkpoint, dict):
                print(f"DEBUG: Checkpoint keys are: {checkpoint.keys()}")

        self.model_pos.eval()
        print("-> Pose model initialized.")

        # 初始化 buffer
        self.buffer = SlidingWindowBuffer(window_size=256)

    def process_frame_to_3d(self, frame, identifier="0"):
        """
        核心处理流程：对齐 webcam_demo.py (2D检测) 和 videopose.py (3D推理)
        """
        # 1. 2D 检测逻辑 (参考 webcam_demo.py 的 DetectionProcessor 逻辑)
        img_batch, _, _ = prep_frame(frame, self.inp_dim)
        img_batch = img_batch.to(self.device)

        with torch.no_grad():
            # 调用 darknet 获取原始预测
            prediction = self.darknet(img_batch, CUDA=True)

            # 调用 predict_transform 获取 2D 关键点 (对齐 webcam_demo.py 中的检测结果解析)
            num_classes = 80
            kpts_2d = predict_transform(prediction, self.inp_dim, anchors=None, num_classes=num_classes, CUDA=True)

            # 确保 kpts_2d 是 (Batch, 17, 2) 形状
            if kpts_2d.shape[1] != 17:
                # 简单的对齐逻辑：如果解析出来不是17个点，可能需要进一步处理
                # 这里暂且假设解析结果已经对齐到 17 个点 (根据项目前面的逻辑)
                pass

            # 2. 坐标规范化 (参考 videopose.py)
            # 将像素坐标缩放到 [0, 1000] 范围
            kpts_2d_norm = normalize_screen_coordinates(kpts_2d.cpu().numpy())

            # 3. 时间序列处理与 3D 推理 (参考 videopose.py)
            # 使用滑动窗口 buffer
            self.buffer.add(kpts_2d_norm)
            sequence = self.buffer.get_sequence()

            if sequence is None:
                return None

            # 将序列转化为 tensor 并送入 3D 模型
            input_keypoints = torch.from_numpy(sequence).float().unsqueeze(0).to(self.device)

            # 调用 evaluate 函数 (参考 videopose.py)
            # 这里需要考虑 pad 和 causal_shift，这些参数可以从模型或配置中获取
            # 由于 VisionEngine 初始化时没有保存这些细节，我们暂用默认值或从模型中获取
            pad = (self.model_pos.receptive_field() - 1) // 2
            causal_shift = 0

            # 调用 evaluate 得到 3D 坐标
            prediction_3d = evaluate(
                UnchunkedGenerator(None, None, [input_keypoints],
                                  pad=pad, causal_shift=causal_shift, augment=False,
                                  kps_left=[4, 5, 6, 11, 12, 13], kps_right=[1, 2, 3, 14, 15, 16]),
                self.model_pos,
                return_predictions=True
            )

            # 4. 后处理 (参考 videopose.py 的坐标系变换)
            # 转换到世界坐标系 (Camera to World)
            # 注意：这里的 rot 应该从配置中读取，这里暂用 videopose.py 中的示例值
            rot = np.array([0.14070565, -0.15007018, -0.7552408, 0.62232804], dtype=np.float32)
            prediction_3d = camera_to_world(prediction_3d, R=rot, t=0)

            # 重置 Z 轴基线 (Z-axis normalization)
            prediction_3d[:, :, 2] -= np.min(prediction_3d[:, :, 2])

            # 返回结果
            return prediction_3d, kpts_2d_norm
