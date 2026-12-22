import numpy as np
from collections import deque
from bvh_skeleton import h36m_skeleton, smartbody_skeleton
import torch
import os
import sys

# 动态修复路径
alpha_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "joints_detectors", "Alphapose"))
if alpha_path not in sys.path:
    sys.path.append(alpha_path)

hrnet_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "joints_detectors", "hrnet"))
if hrnet_path not in sys.path:
    sys.path.append(hrnet_path)

from joints_detectors.Alphapose.gene_npz import generate_kpts as alpha_pose
from joints_detectors.hrnet.pose_estimation.video import generate_kpts as hr_pose
from common.model import TemporalModel

class SlidingWindowBuffer:
    def __init__(self, window_size=5):
        self.window_size = window_size
        self.buffer = deque(maxlen=window_size)

    def add(self, kpts):
        self.buffer.append(kpts)

    def get_sequence(self):
        if len(self.buffer) < self.window_size:
            return None
        return np.array(self.buffer)

class KinematicMapper:
    def __init__(self, mode='h36m'):
        if mode == 'h36m':
            self.skeleton = h36m_skeleton.H36mSkeleton()
        elif mode == 'smartbody':
            self.skeleton = smartbody_skeleton.SmartBodySkeleton()
        else:
            raise ValueError("Mode must be 'h36m' or 'smartbody'")

    def map_to_euler(self, prediction):
        """
        将 3D 关键点转换为旋转数据（欧拉角等）。
        """
        # 简单的示例：这里先返回经过基础缩放的坐标
        return prediction * 1.0

class EMASmoother:
    def __init__(self, alpha=0.8):
        self.alpha = alpha
        self.prev_state = None

    def smooth(self, current_state):
        if self.prev_state is None:
            self.prev_state = current_state
            return current_state

        smoothed = self.alpha * current_state + (1 - self.alpha) * self.prev_state
        self.prev_state = smoothed
        return smoothed

class DataProcessor:
    def __init__(self, mode='h36m', window_size=5, alpha=0.8, device='cuda'):
        self.device = torch.device(device if torch.cuda.is_available() else "cpu")
        self.mapper = KinematicMapper(mode=mode)
        self.smoother = EMASmoother(alpha=alpha)

    def process(self, kpts_3d):
        """
        处理流程：
        1. 接收 3D 关键点
        2. 骨架映射 (Mapping)
        3. 平滑滤波 (Smoothing)
        """
        if kpts_3d is None:
            return None

        # 1. 骨架映射
        mapped_data = self.mapper.map_to_euler(kpts_3d)

        # 2. 平滑滤波
        smoothed_data = self.smoother.smooth(mapped_data)

        return smoothed_data
