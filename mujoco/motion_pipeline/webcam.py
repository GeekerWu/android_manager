# Copyright (c) OpenMMLab. All rights reserved.
import argparse
import time
from typing import List, Tuple
import os
import cv2
import loguru
import numpy as np
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401  # 导入3D绘图工具，新版可省略
import onnxruntime as ort

from pose3d_transformer import Pose3DTransformer
from motion_pipeline.common.camera import normalize_screen_coordinates

logger = loguru.logger

def safe_imshow(title, image):
    # 判断是否在有 DISPLAY 的环境中
    if 'DISPLAY' in os.environ and cv2.getBuildInformation().find('GUI') != -1:
        try:
            cv2.imshow(title, image)
            cv2.waitKey(1)  # 非阻塞等待
            return True
        except cv2.error:
            print("GUI 不可用，跳过 imshow")
    else:
        print("当前环境无图形界面支持")
    return False

def parse_args():
    parser = argparse.ArgumentParser(
        description='RTMPose ONNX 2D pose & H36M 3D pose estimation.Demo')
    parser.add_argument('onnx_file', help='ONNX file path', default='./models/rtmposefullbody.onnx')
    parser.add_argument('h36m_file', help='H36M bin file path', default='./models/pretrained_h36m_detectron_coco.bin')
    parser.add_argument(
        '--camera_index', help='Camera index to use (e.g., 0 for default webcam)', type=int, default=0)
    parser.add_argument(
        '--device', help='device type for inference', default='cpu')
    parser.add_argument(
        '--score_thr', help='Confidence threshold for drawing keypoints '
        'in the 2D and 3D views; points below it are not drawn',
        type=float, default=0.3)
    parser.add_argument(
        '--mujoco', action='store_true',
        help='Also drive the fullbody MuJoCo model from the Euler channels '
        '(driver is created lazily once the converter has calibrated)')
    parser.add_argument(
        '--mujoco_model', default='',
        help='Path to the MuJoCo MJCF model; default: '
        'model/fullbody/mjcf/fullbody_mujoco_update.xml')

    args = parser.parse_args()
    return args

def preprocess(
    img: np.ndarray, input_size: Tuple[int, int] = (192, 256)
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Do preprocessing for RTMPose model inference.

    Args:
        img (np.ndarray): Input BGR image in shape (H, W, 3). The whole
            frame is treated as the bounding box.
        input_size (tuple): Input image size in shape (w, h).

    Returns:
        tuple:
            - resized_img (np.ndarray): Preprocessed image, shape (h, w, 3).
            - center (np.ndarray): Center of the whole-frame bbox, (x, y).
            - scale (np.ndarray): Bbox scale (w, h) after aspect-ratio
                correction in top_down_affine().
    """
    # get shape of image (H, W)
    img_shape = img.shape[:2]
    # bbox in xyxy format: (left, top, right, bottom) of the whole frame
    bbox = np.array([0, 0, img_shape[1], img_shape[0]])

    # get center and scale
    center, scale = bbox_xyxy2cs(bbox, padding=1.25)

    # do affine transformation
    resized_img, scale = top_down_affine(input_size, scale, center, img)

    # normalize image
    mean = np.array([123.675, 116.28, 103.53])
    std = np.array([58.395, 57.12, 57.375])
    resized_img = (resized_img - mean) / std

    return resized_img, center, scale

def build_session(onnx_file: str, device: str = 'cpu') -> ort.InferenceSession:
    """Build onnxruntime session.

    Args:
        onnx_file (str): ONNX file path.
        device (str): Device type for inference.

    Returns:
        sess (ort.InferenceSession): ONNXRuntime session.
    """
    providers = ['CPUExecutionProvider'
                ] if device == 'cpu' else ['CUDAExecutionProvider']
    sess = ort.InferenceSession(path_or_bytes=onnx_file, providers=providers)

    return sess

def inference(sess: ort.InferenceSession, img: np.ndarray) -> np.ndarray:
    """Inference RTMPose model.

    Args:
        sess (ort.InferenceSession): ONNXRuntime session.
        img (np.ndarray): Preprocessed image in shape (h, w, 3); transposed
            to (3, h, w) and wrapped in a list as the single batch input.

    Returns:
        outputs (list[np.ndarray]): Output list of RTMPose model, one array
            per model output (here: SimCC-x and SimCC-y).
    """
    # build input
    input = [img.transpose(2, 0, 1)]

    # build output
    sess_input = {sess.get_inputs()[0].name: input}
    sess_output = []
    for out in sess.get_outputs():
        sess_output.append(out.name)

    # run model
    outputs = sess.run(sess_output, sess_input)
 
    return outputs

def postprocess(outputs: List[np.ndarray],
                model_input_size: Tuple[int, int],
                center: Tuple[int, int],
                scale: Tuple[int, int],
                simcc_split_ratio: float = 2.0
                ) -> Tuple[np.ndarray, np.ndarray]:
    """Postprocess for RTMPose model output.

    Args:
        outputs (np.ndarray): Output of RTMPose model.
        model_input_size (tuple): RTMPose model Input image size.
        center (tuple): Center of bbox in shape (x, y).
        scale (tuple): Bbox scale (w, h), aspect-corrected by preprocess().
        simcc_split_ratio (float): Split ratio of simcc.

    Returns:
        tuple:
            - keypoints (np.ndarray): Rescaled keypoints in image pixels,
              shape (N, K, 2).
            - scores (np.ndarray): Model predict scores, shape (N, K).
            - idx (np.ndarray): Keypoint index per point, shape (N, K),
              i.e. idx[n, k] == k. Use it to label points in visualize()
              and to select body points (e.g. idx < 17 for COCO-17)
              before 2D->3D inference.
    """
    # use simcc to decode
    simcc_x, simcc_y = outputs
    keypoints, scores = decode(simcc_x, simcc_y, simcc_split_ratio)

    # rescale keypoints from model input coordinates back to image pixels
    keypoints = keypoints / model_input_size * scale + center - scale / 2

    # Point index / label for each keypoint, aligned with keypoints/scores.
    idx = np.broadcast_to(np.arange(keypoints.shape[1]), keypoints.shape[:2]).copy()

    return keypoints, scores, idx

def visualize(img: np.ndarray,
            keypoints: np.ndarray,
            scores: np.ndarray,
            idx: np.ndarray = None,
            display_mode: bool = False,
            thr=0.4) -> np.ndarray:
    """Visualize the keypoints and skeleton on image.

    Args:
        img (np.ndarray): Input image in shape.
        keypoints (np.ndarray): Keypoints in image.
        scores (np.ndarray): Model predict scores.
        idx (np.ndarray): Keypoint index per point, shape (N, K), from
            postprocess(); drawn as the label on each point. Falls back
            to 0..K-1 when None.
        display_mode (bool): Accepted for compatibility but unused; this
            function only draws and returns the image. Showing the image
            (cv2.imshow / waitKey) is the caller's job.
        thr (float): Confidence threshold; points and links with a score
            at or below it are not drawn.

    Returns:
        np.ndarray: Visualized image.
    """
    # default color
    skeleton = [(15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11),
                (6, 12), (5, 6), (5, 7), (6, 8), (7, 9), (8, 10), (1, 2),
                (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6), (15, 17),
                (15, 18), (15, 19), (16, 20), (16, 21), (16, 22), (91, 92),
                (92, 93), (93, 94), (94, 95), (91, 96), (96, 97), (97, 98),
                (98, 99), (91, 100), (100, 101), (101, 102), (102, 103),
                (91, 104), (104, 105), (105, 106), (106, 107), (91, 108),
                (108, 109), (109, 110), (110, 111), (112, 113), (113, 114),
                (114, 115), (115, 116), (112, 117), (117, 118), (118, 119),
                (119, 120), (112, 121), (121, 122), (122, 123), (123, 124),
                (112, 125), (125, 126), (126, 127), (127, 128), (112, 129),
                (129, 130), (130, 131), (131, 132)]
    # define color palette and link color (rgb)
    palette = [[51, 153, 255], [0, 255, 0], [255, 128, 0], [0, 255, 255],
                [255, 153, 255], [102, 178, 255], [255, 51, 51]]
    # define link color for each skeleton connection
    link_color = [
        1, 1, 2, 2, 0, 0, 0, 0, 1, 2, 1, 2, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 2, 2,
        2, 2, 2, 2, 2, 4, 4, 4, 4, 5, 5, 5, 5, 6, 6, 6, 6, 1, 1, 1, 1, 2, 2, 2,
        2, 4, 4, 4, 4, 5, 5, 5, 5, 6, 6, 6, 6, 1, 1, 1, 1
    ]
    # define point color for each keypoint
    point_color = [
        0, 0, 0, 0, 0, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 2, 2, 2, 2, 2, 2, 3,
        3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3,
        3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3,
        3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 2,
        4, 4, 4, 4, 5, 5, 5, 5, 6, 6, 6, 6, 1, 1, 1, 1, 3, 2, 2, 2, 2, 4, 4, 4,
        4, 5, 5, 5, 5, 6, 6, 6, 6, 1, 1, 1, 1
    ]
    # draw keypoints and skeleton
    if idx is None:
        idx = np.broadcast_to(np.arange(keypoints.shape[1]), keypoints.shape[:2])
    for kpts, scores, idxs in zip(keypoints, scores, idx):
        keypoints_num = len(scores)
        for pos, (kpt, color, point_idx) in enumerate(zip(kpts, point_color, idxs)):
            if scores[pos] > thr and point_idx < 18:
                point_position=tuple(kpt.astype(np.int32))
                offset=(5, -5)
                text_position = tuple(map (sum, zip(point_position, offset)))
                cv2.putText(img,str(point_idx),text_position,cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0,0,255), 1)
                cv2.circle(img, tuple(kpt.astype(np.int32)), 2, palette[color], 1,cv2.LINE_AA)
        for (start_idx, end_idx), color in zip(skeleton, link_color):
            if start_idx < keypoints_num and end_idx < keypoints_num and scores[start_idx] > thr and scores[end_idx] > thr and start_idx < 18 and end_idx < 18:
                cv2.line(img, tuple(kpts[start_idx].astype(np.int32)),tuple(kpts[end_idx].astype(np.int32)), palette[color], 1,cv2.LINE_AA)
    
    return img

def bbox_xyxy2cs(bbox: np.ndarray,
                padding: float = 1.) -> Tuple[np.ndarray, np.ndarray]:
    """Transform the bbox format from xyxy into (center, scale).

    Args:
        bbox (ndarray): Bounding box(es) in shape (4,) or (n, 4), formatted
            as (left, top, right, bottom).
        padding (float): BBox padding factor multiplied into the scale.
            Default: 1.0

    Returns:
        tuple: A tuple containing center and scale, each of shape (2,) for a
            single bbox or (n, 2) for a batch. The dtype follows the input
            bbox (promoted to float by the 0.5 factor).
            - Center (x, y) of the bbox.
            - Scale (w, h) of the bbox, i.e. (right - left, bottom - top)
              times padding.
    """
    # convert single bbox from (4, ) to (1, 4)
    dim = bbox.ndim
    if dim == 1:
        bbox = bbox[None, :]

    # get bbox center and scale
    x1, y1, x2, y2 = np.hsplit(bbox, [1, 2, 3])
    center = np.hstack([x1 + x2, y1 + y2]) * 0.5
    scale = np.hstack([x2 - x1, y2 - y1]) * padding

    if dim == 1:
        center = center[0]
        scale = scale[0]

    return center, scale

def _fix_aspect_ratio(bbox_scale: np.ndarray,
                    aspect_ratio: float) -> np.ndarray:
    """Extend the scale to match the given aspect ratio.

    Args:
        bbox_scale (np.ndarray): The bbox scale (w, h) in shape (2, )
        aspect_ratio (float): The target ratio of ``w/h``

    Returns:
        np.ndarray: The reshaped image scale in (2, )
    """
    w, h = np.hsplit(bbox_scale, [1])
    bbox_scale = np.where(w > h * aspect_ratio,
                        np.hstack([w, w / aspect_ratio]),
                        np.hstack([h * aspect_ratio, h]))
    return bbox_scale

def _rotate_point(pt: np.ndarray, angle_rad: float) -> np.ndarray:
    """Rotate a point by an angle.

    Args:
        pt (np.ndarray): 2D point coordinates (x, y) in shape (2, )
        angle_rad (float): rotation angle in radian

    Returns:
        np.ndarray: Rotated point in shape (2, )
    """
    sn, cs = np.sin(angle_rad), np.cos(angle_rad)
    rot_mat = np.array([[cs, -sn], [sn, cs]])
    return rot_mat @ pt

def _get_3rd_point(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """To calculate the affine matrix, three pairs of points are required. This
    function is used to get the 3rd point, given 2D points a & b.

    The 3rd point is defined as b plus vector `a - b` rotated by +90
    degrees in (x, y) coordinate order, i.e. (dx, dy) -> (-dy, dx).

    Args:
        a (np.ndarray): The 1st point (x,y) in shape (2, )
        b (np.ndarray): The 2nd point (x,y) in shape (2, )

    Returns:
        np.ndarray: The 3rd point.
    """
    direction = a - b
    c = b + np.r_[-direction[1], direction[0]]
    return c

def get_warp_matrix(center: np.ndarray,
                    scale: np.ndarray,
                    rot: float,
                    output_size: Tuple[int, int],
                    shift: Tuple[float, float] = (0., 0.),
                    inv: bool = False) -> np.ndarray:
    """Calculate the affine transformation matrix that can warp the bbox area
    in the input image to the output size.

    Args:
        center (np.ndarray[2, ]): Center of the bounding box (x, y).
        scale (np.ndarray[2, ]): Scale of the bounding box
            wrt [width, height].
        rot (float): Rotation angle (degree).
        output_size (tuple[int, int]): Size of the destination image
            (w, h).
        shift (tuple[float, float]): Shift translation as a fraction of
            the bbox width/height (added as ``scale * shift``).
            Default (0., 0.).
        inv (bool): Option to inverse the affine transform direction.
            (inv=False: src->dst or inv=True: dst->src)

    Returns:
        np.ndarray: A 2x3 transformation matrix
    """
    shift = np.array(shift)
    src_w = scale[0]
    dst_w = output_size[0]
    dst_h = output_size[1]

    # compute transformation matrix
    rot_rad = np.deg2rad(rot)
    src_dir = _rotate_point(np.array([0., src_w * -0.5]), rot_rad)
    dst_dir = np.array([0., dst_w * -0.5])

    # get three points defining the src rectangle in the original image
    src = np.zeros((3, 2), dtype=np.float32)
    src[0, :] = center + scale * shift
    src[1, :] = center + src_dir + scale * shift
    src[2, :] = _get_3rd_point(src[0, :], src[1, :])

    # get three points defining the dst rectangle in the output image
    dst = np.zeros((3, 2), dtype=np.float32)
    dst[0, :] = [dst_w * 0.5, dst_h * 0.5]
    dst[1, :] = np.array([dst_w * 0.5, dst_h * 0.5]) + dst_dir
    dst[2, :] = _get_3rd_point(dst[0, :], dst[1, :])

    if inv:
        warp_mat = cv2.getAffineTransform(np.float32(dst), np.float32(src))
    else:
        warp_mat = cv2.getAffineTransform(np.float32(src), np.float32(dst))

    return warp_mat

def top_down_affine(input_size: Tuple[int, int], bbox_scale: np.ndarray,
                    bbox_center: np.ndarray,
                    img: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Crop the bbox region and resize it to the model input by an affine
    transform (rotation is fixed at 0 degrees).

    Args:
        input_size (tuple[int, int]): The model input size (w, h).
        bbox_scale (np.ndarray): The bbox scale (w, h) of the img.
        bbox_center (np.ndarray): The bbox center (x, y) of the img.
        img (np.ndarray): The original image.

    Returns:
        tuple:
            - np.ndarray: img after affine transform, shape (h, w, 3).
            - np.ndarray: bbox scale after aspect-ratio correction
              (the warp itself does not change the scale).
    """
    w, h = input_size
    warp_size = (int(w), int(h))

    # reshape bbox to fixed aspect ratio
    bbox_scale = _fix_aspect_ratio(bbox_scale, aspect_ratio=w / h)

    # get the affine matrix
    center = bbox_center
    scale = bbox_scale
    rot = 0
    warp_mat = get_warp_matrix(center, scale, rot, output_size=(w, h))

    # do affine transform
    img = cv2.warpAffine(img, warp_mat, warp_size, flags=cv2.INTER_LINEAR)

    return img, bbox_scale

def get_simcc_maximum(simcc_x: np.ndarray,
                    simcc_y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Get maximum response location and value from simcc representations.

    Note:
        instance number: N
        num_keypoints: K
        SimCC x-axis length: Wx
        SimCC y-axis length: Wy

    Args:
        simcc_x (np.ndarray): x-axis SimCC in shape (N, K, Wx)
        simcc_y (np.ndarray): y-axis SimCC in shape (N, K, Wy)

    Returns:
        tuple:
            - locs (np.ndarray): locations of maximum SimCC responses in shape
                (N, K, 2), i.e. (x index, y index) per keypoint
            - vals (np.ndarray): minimum of the x- and y-axis maximum
                responses, in shape (N, K)
    """
    N, K, Wx = simcc_x.shape
    simcc_x = simcc_x.reshape(N * K, -1)
    simcc_y = simcc_y.reshape(N * K, -1)

    # get maximum value locations
    x_locs = np.argmax(simcc_x, axis=1)
    y_locs = np.argmax(simcc_y, axis=1)
    locs = np.stack((x_locs, y_locs), axis=-1).astype(np.float32)
    max_val_x = np.amax(simcc_x, axis=1)
    max_val_y = np.amax(simcc_y, axis=1)

    # score of a keypoint is the smaller of its x- and y-axis maxima
    mask = max_val_x > max_val_y
    max_val_x[mask] = max_val_y[mask]
    vals = max_val_x
    locs[vals <= 0.] = -1

    # reshape
    locs = locs.reshape(N, K, 2)
    vals = vals.reshape(N, K)

    return locs, vals

def decode(simcc_x: np.ndarray, simcc_y: np.ndarray,
            simcc_split_ratio) -> Tuple[np.ndarray, np.ndarray]:
    """Decode SimCC outputs into keypoint coordinates and scores.

    The coordinate is the argmax index of each SimCC distribution, divided
    by simcc_split_ratio to map it back to model-input pixel coordinates.
    No Gaussian modulation is applied.

    Args:
        simcc_x (np.ndarray): model predicted simcc in x, shape (N, K, Wx).
        simcc_y (np.ndarray): model predicted simcc in y, shape (N, K, Wy).
        simcc_split_ratio (float): The split ratio of simcc.

    Returns:
        tuple:
            - keypoints (np.ndarray): keypoints in model-input coordinates,
              shape (N, K, 2)
            - scores (np.ndarray): scores, shape (N, K)
    """
    keypoints, scores = get_simcc_maximum(simcc_x, simcc_y)
    keypoints /= simcc_split_ratio

    return keypoints, scores

# COCO-17 index -> H36M-17 index. The 2D detector and the 3D model do
# not share a joint order: the model consumes COCO-17 2D points and
# outputs H36M-17 3D points (0=Hip, 1=RightHip, ..., 11=LeftShoulder,
# ..., 16=RightWrist; see bvh_skeleton/h36m_skeleton.py). -1 means the
# COCO point has no H36M counterpart (eyes / ears); H36M joints 0 (Hip),
# 7 (Spine) and 8 (Thorax) likewise have no COCO entry.
COCO2H36M_MAPPING = [
    (0, 10),   # nose -> Head
    (1, -1),   # left_eye
    (2, -1),   # right_eye
    (3, -1),   # left_ear
    (4, -1),   # right_ear
    (5, 11),   # left_shoulder
    (6, 14),   # right_shoulder
    (7, 12),   # left_elbow
    (8, 15),   # right_elbow
    (9, 13),   # left_wrist
    (10, 16),  # right_wrist
    (11, 4),   # left_hip
    (12, 1),   # right_hip
    (13, 5),   # left_knee
    (14, 2),   # right_knee
    (15, 6),   # left_ankle
    (16, 3),   # right_ankle
]

# Persistent matplotlib state: built once, only data is updated per frame.
# Rebuilding the figure every frame (plt.close('all') + new figure) is what
# caused the flicker; keeping the artists lets the user drag/rotate freely.
_POSE3D_STATE = {}

def draw_3d_pose(kpts_3d: np.ndarray, scores: np.ndarray = None,
                 width: int = 640, height: int = 480, thr: float = 0.4):
    """Update a persistent 3D window with joints (17, 3).

    kpts_3d is in world space after camera_to_world in
    Pose3DTransformer.update_and_infer(): x=horizontal, y=depth, z=up,
    with the z baseline grounded so the minimum z over the buffered
    sequence is 0. The display coordinates only rescale that world frame
    to pixel-like magnitudes (1000 / 1002, matching the 2D input
    normalization divisors) and remap the axes so the default view is a
    front view with Y up:

        display X = kpts_3d[:, 0] * 1000   (horizontal)
        display Y = kpts_3d[:, 2] * 1000   (up, world z)
        display Z = kpts_3d[:, 1] * 1002   (depth, world y)

    Note the 1000/1002 factors are display-only scaling, not an inverse
    of the 2D input normalization: the model output is not expressed in
    those normalized input units, and the values are not the original 2D
    pixel positions.

    The 3D model itself outputs no confidence, so `scores` is the 2D
    RTMPose confidence in COCO-17 order. It is remapped to the H36M-17
    order of kpts_3d via COCO2H36M_MAPPING before thresholding; H36M
    joints without a COCO counterpart (Hip, Spine, Thorax) get score 0,
    except Hip, which uses the mean of the two COCO hip scores. Only
    joints with scores >= thr are drawn; below-threshold joints (e.g.
    an arm not in frame, where 2D still emits a hallucinated
    coordinate), their labels and any link touching them are skipped.
    If the Hip score is below thr, nothing is drawn at all. Pass
    scores=None to draw everything. This only affects the display;
    low-confidence 2D points are still fed to the 3D model.

    Joints are 3D scatter points, skeleton links are 3D lines, plus the
    world coordinate axes at the origin. The figure/axes/artists are
    created once; each call only updates their data and redraws, so
    there is no flicker and the view angle survives between frames.
    """
    if kpts_3d is None:
        return
    pts = np.asarray(kpts_3d, dtype=np.float64)
    if pts.ndim == 3:  # (N, 17, 3) -> first person
        pts = pts[0]
    if pts.size == 0:
        return

    if scores is not None:
        coco_scores = np.asarray(scores, dtype=np.float64)
        if coco_scores.ndim > 1:  # (N, 17) -> first person
            coco_scores = coco_scores[0]
        # Remap COCO-17 scores to the H36M-17 order of pts; joints with
        # no COCO counterpart keep score 0 and are not drawn.
        h36m_scores = np.zeros(len(pts))
        for coco_idx, h36m_idx in COCO2H36M_MAPPING:
            if h36m_idx >= 0 and coco_idx < len(coco_scores):
                h36m_scores[h36m_idx] = coco_scores[coco_idx]
        # Hip (H36M 0) has no COCO counterpart: use the mean hip score.
        if len(coco_scores) > 12:
            h36m_scores[0] = 0.5 * (coco_scores[11] + coco_scores[12])
        scores = h36m_scores
    else:
        scores = np.ones(len(pts))

    # Reverse the pre-model normalization and remap to X-right / Y-up / Z-depth.
    disp = np.empty_like(pts)
    disp[:, 0] = pts[:, 0] * 1000.0
    disp[:, 1] = pts[:, 2] * 1000.0
    disp[:, 2] = pts[:, 1] * 1002.0
    pts = disp

    # H36M-17 skeleton, in the order of kpts_3d (see
    # bvh_skeleton/h36m_skeleton.py): Hip -> legs, Hip -> Spine -> ... ->
    # Head, Thorax -> shoulders -> arms.
    skeleton = [(0, 1), (1, 2), (2, 3), (0, 4), (4, 5), (5, 6),
                (0, 7), (7, 8), (8, 9), (9, 10),
                (8, 11), (11, 12), (12, 13),
                (8, 14), (14, 15), (15, 16)]
    link_colors = ['green'] * 6 + ['cyan'] * 4 + ['red'] * 3 + ['orange'] * 3

    state = _POSE3D_STATE
    fig = state.get('fig')
    if fig is None or not plt.fignum_exists(fig.number):
        plt.ion()
        fig = plt.figure(figsize=(width / 100, height / 100))
        ax = fig.add_subplot(111, projection='3d')
        lines = []
        for (start_idx, end_idx), color in zip(skeleton, link_colors):
            line, = ax.plot([0, 0], [0, 0], [0, 0],
                            color=color, linewidth=2)
            lines.append(line)
        # World axes from the display origin (z=0 ground plane); static,
        # drawn once.
        axis_len = 600.0  # 0.6 normalized * 1000 (pixel units)
        for end, color, label in [((axis_len, 0., 0.), 'red', 'X'),
                                  ((0., axis_len, 0.), 'green', 'Y'),
                                  ((0., 0., axis_len), 'blue', 'Z')]:
            ax.plot([0., end[0]], [0., end[1]], [0., end[2]],
                    color=color, linewidth=2)
            ax.text(end[0], end[1], end[2], label, color=color, fontsize=12)
        scat = ax.scatter([0], [0], [0], s=40, c='red',
                          edgecolors='white', depthshade=True)
        texts = [ax.text(0, 0, 0, str(idx), fontsize=8)
                 for idx in range(len(pts))]
        ax.set_xlabel('X')
        ax.set_ylabel('Y')
        ax.set_zlabel('Z')
        ax.set_title('3D Pose (pixel units, X-right / Y-up / Z-depth)')
        # Front view: X horizontal, Y up, Z pointing at the viewer.
        ax.view_init(elev=90, azim=-90)
        fig.tight_layout()
        state.update(fig=fig, ax=ax, lines=lines, scat=scat, texts=texts,
                     limits_set=False)
        plt.show(block=False)

    # --- Only update data from here on; do not touch view angle/limits. ---
    ax = state['ax']
    ok = scores >= thr
    if len(pts) > 0 and not ok[0]:  # Hip below thr: draw nothing.
        ok[:] = False
    for line, (start_idx, end_idx), color in zip(
            state['lines'], skeleton, link_colors):
        # Draw a link only when both endpoint joints pass the threshold.
        if (start_idx < len(pts) and end_idx < len(pts)
                and ok[start_idx] and ok[end_idx]):
            line.set_data_3d([pts[start_idx, 0], pts[end_idx, 0]],
                             [pts[start_idx, 1], pts[end_idx, 1]],
                             [pts[start_idx, 2], pts[end_idx, 2]])
            line.set_visible(True)
            line.set_color(color)
        else:
            line.set_visible(False)
    scat = state['scat']
    scat._offsets3d = (pts[:, 0], pts[:, 1], pts[:, 2])
    # Below-threshold joints get alpha 0 and size 0 (invisible).
    scat.set_facecolors(np.where(ok[:, None], [1.0, 0.0, 0.0, 1.0],
                                 [1.0, 0.0, 0.0, 0.0]))
    scat.set_edgecolors(np.where(ok[:, None], [1.0, 1.0, 1.0, 1.0],
                                 [1.0, 1.0, 1.0, 0.0]))
    # Must be an ndarray: Path3DCollection stores it raw in _sizes3d and
    # indexes it with an np array during draw; a list raises TypeError.
    scat.set_sizes(np.where(ok, 40, 0).astype(np.float64))
    for idx, text in enumerate(state['texts']):
        if idx < len(pts):
            text.set_position((pts[idx, 0], pts[idx, 1], pts[idx, 2]))
            text.set_visible(ok[idx])

    if not state['limits_set']:  # Fix limits once so rotation stays put.
        mins, maxs = pts.min(axis=0), pts.max(axis=0)
        spans = np.maximum(maxs - mins, 1e-6)
        center = (mins + maxs) / 2
        half = spans.max() / 2 * 1.1
        ax.set_xlim(center[0] - half, center[0] + half)
        ax.set_ylim(center[1] - half, center[1] + half)
        ax.set_zlim(center[2] - half, center[2] + half)
        try:
            ax.set_box_aspect((1, 1, 1))
        except Exception:
            pass
        state['limits_set'] = True

    fig.canvas.draw_idle()


def main():
    args = parse_args()
    logger.info('Start running model on RTMPose...')

    # --- 视频流初始化 ---
    cap = cv2.VideoCapture(args.camera_index)
    if not cap.isOpened():
        logger.error(f'Error: Could not open camera index {args.camera_index}. Exiting.')
        return

    # --- 3D 推理引擎初始化 ---
    # 请确保 checkpoint_path 指向你真实的 .bin 权重文件
    logger.info('1. Build 3D pose engine from {}...'.format(args.h36m_file))
    checkpoint_path = args.h36m_file # 示例逻辑，请根据实际修改
    pose_engine = Pose3DTransformer(checkpoint_path=checkpoint_path, device=args.device)

    # --- 2D 模型初始化 ---
    logger.info('2. Build onnx model from {}...'.format(args.onnx_file))
    sess = build_session(args.onnx_file, args.device)
    h, w = sess.get_inputs()[0].shape[2:]
    model_input_size = (w, h)

    # --- 3D 点 -> 欧拉角转换器（校准/映射细节都在 euler_converter 里） ---
    from euler_converter import RealtimeEulerConverter
    euler_converter = RealtimeEulerConverter(
        calibration_frames=30, score_thr=args.score_thr)
    mujoco_driver = None  # lazily created on first calibrated channel

    # 确保资源在使用完毕后能被释放
    try:
        frame_count = 0
        while True:
            # 捕获一帧图像
            ret, img = cap.read()
            if not ret:
                logger.warning('无法从摄像头捕获帧，可能是设备断开或视频结束。退出循环。')
                break

            frame_count += 1
            # 1. 预处理
            logger.info('--- 正在处理帧...')
            try:
                  # 1. 预处理
                  resized_img, center, scale = preprocess(img, model_input_size)

                  # 2. 推理 (2D)
                  outputs = inference(sess, resized_img)

                  # 3. 后处理 (得到 133 个点的 2D 坐标和得分)
                  keypoints, scores, idx = postprocess(outputs, model_input_size, center, scale)

                  # --- 【核心变动：3D 转化】 ---
                  # postprocess 返回 (N, K, 2)；wholebody 前 17 个点即 COCO-17
                  kpts_2d_17 = keypoints[0, :17, :] if keypoints.ndim == 3 else keypoints[:17, :]

                  # Normalize to the [-1, 1] screen space the model was
                  # trained on (same as videopose.py), not [0, 1].
                  kpts_2d_norm = normalize_screen_coordinates(
                      kpts_2d_17, w=1000, h=1002)

                  # 调用 3D 引擎获取结果
                  kpts_3d = pose_engine.update_and_infer(kpts_2d_norm)

                  # 4. 可视化 (2D)
                  # 这里是原来的 visualize 函数，它会画出你在 webcam.py 里加的那些标号
                  newimg = visualize(img, keypoints, scores, idx=idx,
                                     display_mode=True, thr=args.score_thr)

                  # 5. 展示 3D 结果：把 COCO-17 的 2D 置信度一并传入，
                  #    draw_3d_pose 内部按 COCO2H36M_MAPPING 重排到
                  #    3D 输出的 H36M-17 顺序，低于 --score_thr 的点不显示。
                  if kpts_3d is not None:
                      scores_17 = scores[0, :17] if scores.ndim == 3 else scores[:17]
                    #   print(f'draw_3d_pose: {kpts_3d}')  
                      draw_3d_pose(kpts_3d, scores=scores_17, thr=args.score_thr)

                      # 6. 3D 点 -> 欧拉角；校准完成后（每 30 个有效帧）
                      #    驱动 MuJoCo。channel 为 None 表示仍在校准或本帧无效。
                      channel = euler_converter.update(kpts_3d, scores_17)
                      if euler_converter.low_score_joints:
                          # Non-gating: these joints were still converted,
                          # but the driver freezes actuators depending on
                          # them. Log throttled so it does not flood.
                          if frame_count % 30 == 0:
                              logger.info(
                                  'low-score COCO joints (driver will '
                                  f'freeze dependent actuators): '
                                  f'{euler_converter.low_score_joints}')
                      if channel is None:
                        logger.info(f"euler None: valid={euler_converter.valid_count} "
                        f"ready={euler_converter.header_ready} "
                        f"reason={euler_converter.last_reject_reason!r} "
                        f"min_score={scores_17.min():.2f}")
                      if channel is not None:
                          if args.mujoco and mujoco_driver is None:
                              from mujoco_driver import MujocoDriver
                              mujoco_driver = MujocoDriver(
                                  model_path=args.mujoco_model or None,
                                  channel_layout=euler_converter.channel_layout,
                                  score_thr=args.score_thr)
                              logger.info('MuJoCo driver started')
                          if mujoco_driver is not None:
                              mujoco_driver.update(
                                  channel, scores=scores_17,
                                  score_thr=args.score_thr)
                          else:
                              logger.debug(f'euler channel: {channel}')

            except Exception as e:
                # Log and skip this frame; do NOT retry the same failing
                # block here (the old retry re-raised and killed the loop).
                logger.error(f"处理当前帧时发生错误: {e}")
                if 'newimg' in locals():
                    cv2.imshow('RTMPose Detection (Error)', newimg)
                cv2.waitKey(1)
                continue
            cv2.imshow('RTMPose Detection', newimg)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
    finally:
        if mujoco_driver is not None:
            mujoco_driver.close()
        cap.release()
        cv2.destroyAllWindows()
        logger.info('Webcam 资源已释放，程序退出。')

if __name__ == '__main__':
    # 启动命令sample：python webcam.py ./models/rtmposefullbody.onnx ./models/pretrained_h36m_detectron_coco.bin --camera_index 0
    main()