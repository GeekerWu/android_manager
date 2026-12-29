"""Euler channel -> MuJoCo driver.

Migrated from ``fullbody_mujoco_loadmodel.py``: the actuator mapping and
the ``final_chain`` pre-build are kept verbatim, only the BVH-file input
is replaced by a per-frame Euler ``channel`` from
``euler_converter.RealtimeEulerConverter``. No BVH file and no
``bvh_parser`` are involved in the realtime path anymore.

``channel_index`` semantics match ``SmartBodySkeleton.pose2euler`` /
``bvh_helper_SmartBody``: for non-root joints 0=Zrotation, 1=Xrotation,
2=Yrotation; for the root (Hips) the first three entries are the
position, which the mapping uses as-is (as the original script did).
"""

import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.abspath(os.path.join(_current_dir, ".."))
for _p in (_project_root, _current_dir):
    if _p not in sys.path:
        sys.path.append(_p)

import mujoco  # noqa: E402
import mujoco.viewer  # noqa: E402

# ACTUATOR_name -> (BVH_joint_name, channel_index, gain, sign, offset_deg)
# Copied verbatim from fullbody_mujoco_loadmodel.py.
ACTUATOR_TO_BVH_MAPPING = {
    "right_leg_roll":       ("RightUpLeg",  0, 1,  1, 0  ),
    "right_leg_up":         ("RightUpLeg",  1, 1, -1, 20  ),
    "right_leg_outside":    ("RightUpLeg",  2, 1, -1, 0  ),
    "right_knee":           ("RightLeg",    1, 1, -1, 0  ),
    "right_lowerleg":       ("RightLeg",    2, 1,  1, 0  ),
    "right_ankle":          ("RightFoot",   2, 1, -1, 0  ),
    "right_foot":           ("RightFoot",   1, 1, -1, 0  ),

    "left_leg_roll":        ("LeftUpLeg",   0, 1,  1, 0  ),
    "left_leg_up":          ("LeftUpLeg",   1, 1,  1, -20  ),
    "left_leg_outside":     ("LeftUpLeg",   2, 1, -1, 0  ),
    "left_knee":            ("LeftLeg",     1, 1,  1, 0  ),
    "left_lowerleg":        ("LeftLeg",     2, 1, -1, 0  ),
    "left_ankle":           ("LeftFoot",    2, 1, -1, 0  ),
    "left_foot":            ("LeftFoot",    1, 1,  1, 0  ),

    "lowerbody_up":         ("Hips",        0, 1, -1, 20  ),
    "lowerbody_roll":       ("Hips",        2, 1,  1, 0  ),
    "upbody_up":            ("Spine",       1, 1,  1, 0  ),
    "upbody_roll":          ("Spine",       0, 1,  1, 0  ),
    "upbody_rotation":      ("Spine",       2, 1,  1, 0  ),
    "neck_roll":            ("Spine3",      0, 1,  1, 0  ),
    "neck_up":              ("Spine3",      1, 1,  1, 0  ),
    "neck_rotation":        ("Spine3",      2, 1,  1, 0  ),
    "head_up":              ("Neck",        0, 1,  1, 0  ),

    "left_shoulder_up":     ("LeftArm",     2, 1,  1, 90 ),
    "left_shoulder_roll":   ("LeftArm",     0, 1, -1, -90  ),
    "left_arm":             ("LeftArm",     1, 1, -1, 90  ),
    "left_elbow":           ("LeftForeArm", 2, 1,  1, 0  ),
    "left_lower_arm":       ("LeftForeArm", 1, 1,  1, 0  ),

    "right_shoulder_up":    ("RightArm",    2, 1, -1, -90  ),
    "right_shoulder_roll":  ("RightArm",    0, 1, -1, 90  ),
    "right_arm":            ("RightArm",    1, 1, -1, 90  ),
    "right_elbow":          ("RightForeArm",2, 1,  1, 0  ),
    "right_lower_arm":      ("RightForeArm",1, 1,  1, 0  ),
}

UNIT_CONVERSION = np.pi / 180.0

# BVH joint -> COCO-17 indices its Euler angle depends on, following
# ``SmartBodySkeleton.pose2euler``: a joint's angle is built from its
# own point and its child(ren), so e.g. RightLeg depends on the ankle
# (child of RightFoot's parent chain) and LeftArm on elbow/wrist.
# Filtering on the joint's own index alone would let a bad ankle drive
# the knee. Hips/Spine depend on the hip pair + shoulder pair (their
# H36M Spine/Thorax points have no COCO counterpart, so the hip pair
# -- already gated in the converter -- is the proxy); Neck/Head use
# the nose (COCO 0).
JOINT_SCORE_DEPS = {
    "Hips":         (11, 12),
    "RightUpLeg":   (12, 14, 16),
    "RightLeg":     (14, 16),
    "RightFoot":    (16,),
    "LeftUpLeg":    (11, 13, 15),
    "LeftLeg":      (13, 15),
    "LeftFoot":     (15,),
    "Spine":        (11, 12, 5, 6),
    "Spine3":       (5, 6),
    "Neck":         (5, 6, 0),
    "Head":         (0,),
    "LeftArm":      (5, 7, 9),
    "LeftForeArm":  (7, 9),
    "LeftHand":     (9,),
    "RightArm":     (6, 8, 10),
    "RightForeArm": (8, 10),
    "RightHand":    (10,),
}

# Default model: mujoco/model/fullbody/mjcf/fullbody_mujoco_update.xml
# (two levels up from this file, which lives in motion_pipeline/).
DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parent.parent
    / "model" / "fullbody" / "mjcf" / "fullbody_mujoco_update.xml"
)


class MujocoDriver:
    """Drive the fullbody MuJoCo model from per-frame Euler channels."""

    def __init__(self, model_path: Optional[str] = None,
                 channel_layout: Optional[Dict[str, int]] = None,
                 use_viewer: bool = True, tol: float = 0.04,
                 max_steps: int = 100, score_thr: float = 0.3):
        if channel_layout is None:
            raise ValueError(
                "channel_layout is required: pass "
                "RealtimeEulerConverter.channel_layout")
        self.tol = tol
        self.max_steps = max_steps
        self.score_thr = score_thr
        # act_idx -> last target applied; frozen actuators hold this.
        self._last_targets: Dict[int, float] = {}

        self.model = mujoco.MjModel.from_xml_path(
            str(model_path) if model_path else str(DEFAULT_MODEL_PATH))
        self.data = mujoco.MjData(self.model)

        self._viewer_cm = None
        self.viewer = None
        if use_viewer:
            self._viewer_cm = mujoco.viewer.launch_passive(
                self.model, self.data)
            self.viewer = self._viewer_cm.__enter__()

        self.final_chain = self._build_chain(channel_layout)

    def _build_chain(self, channel_layout: Dict[str, int]) -> List[dict]:
        """Pre-resolve actuator -> (channel slot, qpos index) once."""
        joint_qpos_map = {}
        for i in range(self.model.njnt):
            joint = self.model.joint(i)
            if joint.name:
                joint_qpos_map[joint.name] = joint.qposadr[0].item()

        chain = []
        for act_idx, act_name in enumerate(
                self.model.actuator(i).name
                for i in range(self.model.nactuator)):
            if act_name not in ACTUATOR_TO_BVH_MAPPING:
                continue
            bvh_joint_name, channel_idx, gain, sign, offset = \
                ACTUATOR_TO_BVH_MAPPING[act_name]
            if bvh_joint_name not in channel_layout:
                continue
            mujoco_joint_name = act_name + "_joint"
            qpos_idx = joint_qpos_map.get(mujoco_joint_name, -1)
            if qpos_idx < 0:
                continue
            chain.append({
                "act_idx": act_idx,
                "start_idx": channel_layout[bvh_joint_name],
                "channel_idx": channel_idx,
                "gain": gain,
                "sign": sign,
                "qpos_idx": qpos_idx,
                "joint_name": mujoco_joint_name,
                "offset": offset,
                "score_deps": JOINT_SCORE_DEPS.get(bvh_joint_name, ()),
            })
        return chain

    def compute_targets(self, channel) -> List[float]:
        targets = []
        for entry in self.final_chain:
            raw_angle = channel[entry["start_idx"] + entry["channel_idx"]]
            target = ((raw_angle + entry["offset"]) * UNIT_CONVERSION
                      * entry["gain"] * entry["sign"])
            while abs(target) > np.pi:
                target -= np.pi if target > np.pi else -np.pi
            targets.append(target)
        return targets

    def _is_active(self, entry: dict, scores, score_thr: float) -> bool:
        """False when any COCO joint the angle depends on is low-score."""
        if scores is None or not entry["score_deps"]:
            return True
        coco_scores = np.asarray(scores, dtype=np.float64)
        if coco_scores.ndim > 1:
            coco_scores = coco_scores[0]
        return all(coco_scores[i] >= score_thr for i in entry["score_deps"])

    def update(self, channel, max_steps: Optional[int] = None,
               tol: Optional[float] = None, scores=None,
               score_thr: Optional[float] = None) -> int:
        """Drive mapped actuators toward this frame's targets.

        Steps the physics until every *active* joint is within ``tol``
        (rad) or ``max_steps`` is hit -- the same settle loop as
        ``fullbody_mujoco_loadmodel.py``. Returns the number of steps.

        When ``scores`` (COCO-17, shape ``(17,)`` or ``(1, 17)``) is
        given, an actuator whose joint's Euler angle depends on a
        low-confidence COCO joint (see ``JOINT_SCORE_DEPS``) is frozen:
        it keeps its last applied target instead of chasing a bogus
        angle, and does not block the settle check. ``scores=None``
        (e.g. the offline smoke test) drives everything.
        """
        if not self.final_chain:
            return 0
        max_steps = self.max_steps if max_steps is None else max_steps
        tol = self.tol if tol is None else tol
        score_thr = self.score_thr if score_thr is None else score_thr
        targets = self.compute_targets(channel)

        active = []
        for entry, target in zip(self.final_chain, targets):
            if self._is_active(entry, scores, score_thr):
                self._last_targets[entry["act_idx"]] = target
                active.append((entry, target))
            else:
                last = self._last_targets.get(entry["act_idx"])
                if last is not None:
                    # Hold position: keep the previous target applied.
                    self.data.ctrl[entry["act_idx"]] = last
        if not active:
            return 0

        steps = 0
        while True:
            reached = all(
                abs(self.data.qpos[entry["qpos_idx"]] - target) <= tol
                for entry, target in active)
            if reached or steps >= max_steps:
                return steps
            for entry, target in active:
                self.data.ctrl[entry["act_idx"]] = target
            mujoco.mj_step(self.model, self.data)
            if self.viewer is not None:
                self.viewer.sync()
            time.sleep(0.001)
            steps += 1

    def close(self) -> None:
        if self._viewer_cm is not None:
            self._viewer_cm.__exit__(None, None, None)
            self._viewer_cm = None
            self.viewer = None


def _default_channel_layout() -> Dict[str, int]:
    """Channel layout from a degenerate all-zero header, for tests only."""
    try:
        from bvh_skeleton import smartbody_skeleton
    except ImportError:
        from motion_pipeline.bvh_skeleton import smartbody_skeleton

    skeleton = smartbody_skeleton.SmartBodySkeleton()
    header = skeleton.get_bvh_header(np.zeros((1, 17, 3), dtype=np.float64))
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


def _main() -> None:
    """Standalone smoke test: drive the model through a few poses.

    Channel order per joint is (Z, X, Y) -- see module docstring. Each
    pose is held until the settle loop reports it reached (or hits
    ``max_steps``), then the next pose is applied.
    """
    layout = _default_channel_layout()
    print("channel layout:", layout)
    driver = MujocoDriver(channel_layout=layout)
    try:
        print(f"mapped actuators: {len(driver.final_chain)}")

        def pose(**joint_euler):
            channel = [0.0] * 51
            for joint, (z, x, y) in joint_euler.items():
                start = layout[joint]
                channel[start:start + 3] = [z, x, y]
            return channel

        test_poses = [
            ("zero (initial pose)", pose()),
            ("left arm raised", pose(LeftArm=(0, 0, 90),
                                     LeftForeArm=(0, 0, 90))),
            ("right knee bent", pose(RightLeg=(0, 45, 0))),
            ("back to zero", pose()),
        ]
        for name, channel in test_poses:
            steps = driver.update(channel)
            print(f"pose {name!r}: settled in {steps} steps")
            time.sleep(0.5)  # let the viewer show the pose

        if driver.viewer is not None:
            print("viewer holding open -- press ESC to quit")
            while driver.viewer.is_running():
                mujoco.mj_step(driver.model, driver.data)
                driver.viewer.sync()
                time.sleep(0.001)
    finally:
        driver.close()


if __name__ == "__main__":
    _main()