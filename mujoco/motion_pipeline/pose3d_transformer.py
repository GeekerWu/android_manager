import torch
import numpy as np
import os
import sys
from collections import deque
from typing import Optional, Tuple

# Path setup: project_root (mujoco/) for `motion_pipeline.common.*`, and
# current_dir (motion_pipeline/) for the bare `common.*` imports used
# inside common/camera.py and common/quaternion.py.
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, ".."))
for _p in (project_root, current_dir):
    if _p not in sys.path:
        sys.path.append(_p)

# Core components, same sources as video_to_bvh/videopose.py.
# evaluate lives in common.utils (loss.py only has mpjpe-style losses).
from motion_pipeline.common.model import TemporalModel
from motion_pipeline.common.generators import UnchunkedGenerator
from motion_pipeline.common.utils import evaluate
from motion_pipeline.common.camera import camera_to_world

class Pose3DTransformer:
    """
    核心3D转化引擎：负责从2D关键点序列推理出3D空间坐标。
    包含：滑窗缓存、数据对齐、模型推理、坐标系转换。
    """
    def __init__(self, checkpoint_path: str, device: str = 'cuda',
                channels: int = 1024, dropout: float = 0.25,
                dense: bool = False, window_size: int = 256):
        self.device = torch.device(device if torch.cuda.is_available() else "cpu")

        # 1. 初始化模型 (参考 vision_engine_legacy.py 第 78-81 行)
        print(f"-> Initializing 3D Pose Model on {self.device}...")
        self.model_pos = TemporalModel(
            17, 2, 17,
            filter_widths=[3, 3, 3, 3, 3],
            causal=True,
            dropout=dropout,
            channels=channels,
            dense=dense
        )

        # 2. 加载权重 (参考 vision_engine_legacy.py 第 85-106 行)
        if os.path.isdir(checkpoint_path):
            chk_filename = os.path.join(checkpoint_path, "pretrained_h36m_detectron_coco.bin")
        else:
            chk_filename = checkpoint_path

        print(f'-------------- Loading 3D Model Weights: {chk_filename}')
        try:
            # Load directly onto the target device (videopose.py loads into
            # an already-.cuda() model; either way weights must end up on
            # the same device as the inputs).
            checkpoint = torch.load(chk_filename, map_location=self.device)
            if 'model_pos' in checkpoint:
                self.model_pos.load_state_dict(checkpoint['model_pos'])
            else:
                self.model_pos.load_state_dict(checkpoint)
            print(f'-------------- 3D Model Weights Loaded Successfully')
        except Exception as e:
            print(f"!!! Error: Failed to load weights {chk_filename}: {e}")
            raise e

        self.model_pos.to(self.device)
        self.model_pos.eval()
        print("-> Pose Model Initialized.")

        # 3. 初始化滑动窗口缓存
        self.buffer = deque(maxlen=window_size)

        # 4. 坐标变换参数：camera_to_world 使用的四元数旋转 (videopose.py:149)。
        # 注意不是 4x4 矩阵；之前手写的矩阵把四元数分量误当矩阵元素了。
        self.camera_rot = np.array(
            [0.14070565, -0.15007018, -0.7552408, 0.62232804], dtype=np.float32)

    def update_and_infer(self, kpts_2d: np.ndarray) -> Optional[np.ndarray]:
        """Append one 2D frame (17, 2) and, once enough history exists,
        run the temporal model over the whole buffered sequence.

        The model consumes a time series (T, 17, 2) -- a single frame
        alone is meaningless to it -- so inference uses every frame in
        the buffer, exactly like videopose.py runs over a whole video.
        Returns the latest frame's world-space 3D joints (17, 3), or
        None while warming up.
        """
        if np.shape(kpts_2d) != (17, 2):
            raise ValueError(
                f"update_and_infer expects a single (17, 2) frame, got {np.shape(kpts_2d)}")

        self.buffer.append(np.asarray(kpts_2d, dtype=np.float32))

        # The temporal model only needs its receptive field of frames
        # (11 for filter_widths=[3]*5); no need to wait for a full
        # 256-frame window before the first 3D output.
        if len(self.buffer) < self.model_pos.receptive_field():
            return None

        # Inference over the buffered sequence as a numpy array, same
        # as videopose.py:138-142 (UnchunkedGenerator pads the time axis
        # itself; evaluate() casts to float32 and moves to the model's
        # device).
        pad = (self.model_pos.receptive_field() - 1) // 2
        input_keypoints= np.array(self.buffer)
        # print(f"-> 输入关键点形状: {input_keypoints.shape}, sample:{input_keypoints[0]}, pad: {pad}")
        generator = UnchunkedGenerator(
            None, None, [input_keypoints],
            pad=pad, causal_shift=0, augment=False,
            kps_left=[4, 5, 6, 11, 12, 13], kps_right=[1, 2, 3, 14, 15, 16],
            joints_left=[4, 5, 6, 11, 12, 13], joints_right=[1, 2, 3, 14, 15, 16])

        prediction = evaluate(generator, self.model_pos, return_predictions=True)
        print(f"-> 3D 推理输出形状: {prediction.shape}")
        # print(f"-> 3D 推理输出形状: {prediction.shape} , sample:{prediction[0]}")
        # Camera -> world over the whole sequence, then ground the Z
        # baseline (videopose.py:150-153). Only the latest frame is
        # returned for real-time display.
        prediction = camera_to_world(prediction, R=self.camera_rot, t=0)
        prediction[:, :, 2] -= np.min(prediction[:, :, 2])
        return prediction[-1]