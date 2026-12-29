"""Realtime 3D keypoints -> Euler-angle channel converter.

Thin wrapper around ``bvh_skeleton.smartbody_skeleton.SmartBodySkeleton``
(``pose2euler``): the same skeleton ``video_to_bvh/videopose.py`` uses for
its default on-disk BVH, so the channel layout matches
``fullbody_mujoco_loadmodel.py``'s ``ACTUATOR_TO_BVH_MAPPING``.

Input is the raw ``(17, 3)`` H36M world-space frame returned by
``Pose3DTransformer.update_and_infer()`` (x=horizontal, y=depth, z=up).
SmartBody expects Y-up, so each frame is converted with ``(-X, Z, Y)``
before ``pose2euler`` -- exactly what ``write_smartbody_bvh`` does.

Header handling (the only part that needs a sequence):
``get_bvh_header`` averages bone lengths over a window of frames.
``update()`` collects valid frames until ``calibration_frames`` are
collected, builds the header once, then converts every frame with a
single ``pose2euler`` call. The header is rebuilt from a rolling window
every ``calibration_frames`` new valid frames so its offsets keep
tracking the current pose; ``pose2euler`` itself only uses the header's
topology / rotation order, so rebuilding never changes the Euler math.
Invalid frames (low hip confidence, non-finite or degenerate points)
never enter the window and return ``None``. Low confidence on other
joints does not reject the frame; it is reported via
``low_score_joints`` for the driver to filter per actuator.
"""

import argparse
import os
import sys
from collections import deque
from typing import Dict, List, Optional

import numpy as np

# Same path setup as pose3d_transformer.py: project root (mujoco/) for
# ``motion_pipeline.*`` and this directory for the bare ``bvh_skeleton.*``
# package import used by videopose.py.
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.abspath(os.path.join(_current_dir, ".."))
for _p in (_project_root, _current_dir):
    if _p not in sys.path:
        sys.path.append(_p)

try:
    from bvh_skeleton import smartbody_skeleton
except ImportError:  # running as part of the motion_pipeline package
    from motion_pipeline.bvh_skeleton import smartbody_skeleton


# COCO-17 indices monitored (not gated) for low confidence: shoulders,
# hips, knees, ankles. Only the hip mean gates validity -- a low score
# elsewhere is recorded in ``low_score_joints`` and left for
# ``mujoco_driver`` to filter per actuator, so one occluded foot does not
# freeze the whole channel. Hip (H36M 0) has no COCO counterpart, so it
# is checked via the hip mean.
_MONITORED_COCO_INDICES = [5, 6, 11, 12, 13, 14, 15, 16]


class RealtimeEulerConverter:
    """Convert one ``(17, 3)`` 3D pose frame per call into an Euler channel.

    ``update()`` returns ``None`` while calibrating (fewer than
    ``calibration_frames`` valid frames seen) or for an invalid frame;
    otherwise it returns the flat channel list produced by
    ``SmartBodySkeleton.pose2euler``: root position (3) + root Euler (3),
    then 3 Euler values per remaining joint, in header traversal order.
    All angles are in degrees.
    """

    def __init__(self, calibration_frames: int = 30, score_thr: float = 0.3):
        self.calibration_frames = calibration_frames
        self.score_thr = score_thr
        self._skeleton = smartbody_skeleton.SmartBodySkeleton()
        self._header = None
        self._layout: Optional[Dict[str, int]] = None
        self._window: deque = deque(maxlen=calibration_frames)
        self._since_build = 0
        self.valid_count = 0  # total valid frames seen (diagnostics)
        self.last_reject_reason = ""  # why the last frame was rejected
        # [(coco_idx, score)] below score_thr in the last accepted frame
        # (non-gating diagnostics; driver filters on these per actuator).
        self.low_score_joints: List = []

    @property
    def header_ready(self) -> bool:
        return self._header is not None

    @property
    def channel_layout(self) -> Optional[Dict[str, int]]:
        """Joint name -> start index in the channel (None until calibrated)."""
        return dict(self._layout) if self._layout is not None else None

    def reset(self) -> None:
        """Drop the header and calibration window (e.g. person re-enters)."""
        self._header = None
        self._layout = None
        self._window.clear()
        self._since_build = 0

    # --- internals -------------------------------------------------------

    @staticmethod
    def _to_smartbody_coords(pose: np.ndarray) -> np.ndarray:
        """Z-up world (x, y, z) -> SmartBody Y-up (-x, z, y)."""
        out = np.empty_like(pose, dtype=np.float64)
        out[:, 0] = -pose[:, 0]
        out[:, 1] = pose[:, 2]
        out[:, 2] = pose[:, 1]
        return out

    def _is_valid(self, kpts_3d: np.ndarray,
                scores: Optional[np.ndarray]) -> bool:
        if np.shape(kpts_3d) != (17, 3) or not np.all(np.isfinite(kpts_3d)):
            self.last_reject_reason = f"bad shape {np.shape(kpts_3d)}"
            return False
        self.low_score_joints = []
        if scores is not None:
            coco_scores = np.asarray(scores, dtype=np.float64)
            if coco_scores.ndim > 1:
                coco_scores = coco_scores[0]
            if len(coco_scores) <= 12:
                self.last_reject_reason = "scores too short"
                return False
            # Hip (H36M 0) has no COCO counterpart: mean of the two hips.
            # This is the only score gate: the root position/orientation
            # in the channel is derived from the hips, so a frame with
            # unreliable hips cannot be trusted at all.
            if 0.5 * (coco_scores[11] + coco_scores[12]) < self.score_thr:
                self.last_reject_reason = "hip score below thr"
                return False
            # Other monitored joints are only recorded, not gated: a
            # single occluded foot/knee must not freeze the whole
            # channel. mujoco_driver filters per actuator on the same
            # threshold instead.
            for i in _MONITORED_COCO_INDICES:
                if i < len(coco_scores) and coco_scores[i] < self.score_thr:
                    self.low_score_joints.append((i, float(coco_scores[i])))
        # Degenerate skeleton guard on H36M indices: left/right shoulder
        # (11/14) and left/right hip (1/4) widths must be non-zero.
        if np.linalg.norm(kpts_3d[11] - kpts_3d[14]) < 1e-6:
            self.last_reject_reason = "degenerate shoulder width"
            return False
        if np.linalg.norm(kpts_3d[1] - kpts_3d[4]) < 1e-6:
            self.last_reject_reason = "degenerate hip width"
            return False
        return True

    def _compute_layout(self, header) -> Dict[str, int]:
        """Joint name -> channel start index, mirroring pose2euler's walk.

        The root contributes 6 values (3 position + 3 Euler); every other
        visited joint contributes 3 Euler values. End sites are skipped.
        """
        layout: Dict[str, int] = {}
        pos = 0
        stack = [header.root]
        while stack:
            node = stack.pop()
            layout[node.name] = pos
            pos += 6 if node.is_root else 3
            for child in node.children[::-1]:
                if not child.is_end_site:
                    stack.append(child)
        return layout

    def _build_header(self) -> None:
        self._header = self._skeleton.get_bvh_header(
            np.array(self._window, dtype=np.float64))
        self._layout = self._compute_layout(self._header)
        self._since_build = 0

    # --- public API ------------------------------------------------------

    def update(self, kpts_3d: np.ndarray,
                scores: Optional[np.ndarray] = None
                ) -> Optional[List[float]]:
        """Convert one raw ``(17, 3)`` frame; ``None`` until calibrated."""
        if not self._is_valid(kpts_3d, scores):
            return None
        converted = self._to_smartbody_coords(np.asarray(kpts_3d, dtype=np.float64))
        self._window.append(converted)

        if self._header is None:
            if len(self._window) >= self.calibration_frames:
                self._build_header()
            else:
                return None
        print(f"Header ready: {self.header_ready}, layout: {self.channel_layout}")
        channel = self._skeleton.pose2euler(converted, self._header)

        self._since_build += 1
        if self._since_build >= self.calibration_frames:
            self._build_header()  # offsets follow; Euler math unaffected
        return channel


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline check: .npy (T, 17, 3) -> Euler channels")
    parser.add_argument("npy_file", nargs="?",
                        help="Recorded kpts_3d sequence, shape (T, 17, 3)")
    parser.add_argument("--calibration_frames", type=int, default=30)
    parser.add_argument("--score_thr", type=float, default=0.3)
    args = parser.parse_args()

    if not args.npy_file:
        parser.print_help()
        return

    poses = np.load(args.npy_file)
    if poses.ndim != 3 or poses.shape[1:] != (17, 3):
        raise ValueError(f"expected (T, 17, 3), got {poses.shape}")

    converter = RealtimeEulerConverter(
        calibration_frames=args.calibration_frames, score_thr=args.score_thr)
    for frame_idx, pose in enumerate(poses):
        channel = converter.update(pose)
        if channel is not None:
            print(f"frame {frame_idx}: layout={converter.channel_layout}")
            print(f"frame {frame_idx}: channel={channel}")
            break
    else:
        print("no valid calibrated frame found")


if __name__ == "__main__":
    _main()