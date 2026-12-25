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
    
    args = parser.parse_args()
    return args

def preprocess(
    img: np.ndarray, input_size: Tuple[int, int] = (192, 256)
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Do preprocessing for RTMPose model inference.

    Args:
        img (np.ndarray): Input image in shape.
        input_size (tuple): Input image size in shape (w, h).

    Returns:
        tuple:
            - resized_img (np.ndarray): Preprocessed image.
            - center (np.ndarray): Center of image.
            - scale (np.ndarray): Scale of image.
    """
    # get shape of image
    img_shape = img.shape[:2]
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
        img (np.ndarray): Input image in shape.

    Returns:
        outputs (np.ndarray): Output of RTMPose model.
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
        scale (tuple): Scale of bbox in shape (w, h).
        simcc_split_ratio (float): Split ratio of simcc.

    Returns:
        tuple:
            - keypoints (np.ndarray): Rescaled keypoints, shape (N, K, 2).
            - scores (np.ndarray): Model predict scores, shape (N, K).
            - idx (np.ndarray): Keypoint index per point, shape (N, K),
              i.e. idx[n, k] == k. Use it to label points in visualize()
              and to select body points (e.g. idx < 17 for COCO-17)
              before 2D->3D inference.
    """
    # use simcc to decode
    simcc_x, simcc_y = outputs
    keypoints, scores = decode(simcc_x, simcc_y, simcc_split_ratio)

    # rescale keypoints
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
        display_mode (bool): If True, displays the image and waits for a key press.
        thr (float): Threshold for visualize. 置信度阈值！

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
            if scores[pos] > thr:
                point_position=tuple(kpt.astype(np.int32))
                offset=(5, -5)
                text_position = tuple(map (sum, zip(point_position, offset)))
                cv2.putText(img,str(point_idx),text_position,cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0,0,255), 1)
                cv2.circle(img, tuple(kpt.astype(np.int32)), 2, palette[color], 1,cv2.LINE_AA)
        for (start_idx, end_idx), color in zip(skeleton, link_color):
            if start_idx < keypoints_num and end_idx < keypoints_num and scores[start_idx] > thr and scores[end_idx] > thr:
                cv2.line(img, tuple(kpts[start_idx].astype(np.int32)),tuple(kpts[end_idx].astype(np.int32)), palette[color], 1,cv2.LINE_AA)
    
    return img

def bbox_xyxy2cs(bbox: np.ndarray,
                padding: float = 1.) -> Tuple[np.ndarray, np.ndarray]:
    """Transform the bbox format from (x,y,w,h) into (center, scale)

    Args:
        bbox (ndarray): Bounding box(es) in shape (4,) or (n, 4), formatted
            as (left, top, right, bottom)
        padding (float): BBox padding factor that will be multilied to scale.
            Default: 1.0

    Returns:
        tuple: A tuple containing center and scale.
            - np.ndarray[float32]: Center (x, y) of the bbox in shape (2,) or
                (n, 2)
            - np.ndarray[float32]: Scale (w, h) of the bbox in shape (2,) or
                (n, 2)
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
        scale (np.ndarray): The image scale (w, h) in shape (2, )
        aspect_ratio (float): The ratio of ``w/h``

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

    The 3rd point is defined by rotating vector `a - b` by 90 degrees
    anticlockwise, using b as the rotation center.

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
        output_size (np.ndarray[2, ] | list(2,)): Size of the
            destination heatmaps.
        shift (0-100%): Shift translation ratio wrt the width/height.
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

    # get four corners of the src rectangle in the original image
    src = np.zeros((3, 2), dtype=np.float32)
    src[0, :] = center + scale * shift
    src[1, :] = center + src_dir + scale * shift
    src[2, :] = _get_3rd_point(src[0, :], src[1, :])

    # get four corners of the dst rectangle in the input image
    dst = np.zeros((3, 2), dtype=np.float32)
    dst[0, :] = [dst_w * 0.5, dst_h * 0.5]
    dst[1, :] = np.array([dst_w * 0.5, dst_h * 0.5]) + dst_dir
    dst[2, :] = _get_3rd_point(dst[0, :], dst[1, :])

    if inv:
        warp_mat = cv2.getAffineTransform(np.float32(dst), np.float32(src))
    else:
        warp_mat = cv2.getAffineTransform(np.float32(src), np.float32(dst))

    return warp_mat

def top_down_affine(input_size: dict, bbox_scale: dict, bbox_center: dict,
                    img: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Get the bbox image as the model input by affine transform.

    Args:
        input_size (dict): The input size of the model.
        bbox_scale (dict): The bbox scale of the img.
        bbox_center (dict): The bbox center of the img.
        img (np.ndarray): The original image.

    Returns:
        tuple: A tuple containing center and scale.
            - np.ndarray[float32]: img after affine transform.
            - np.ndarray[float32]: bbox scale after affine transform.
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
        heatmap height: H
        heatmap width: W

    Args:
        simcc_x (np.ndarray): x-axis SimCC in shape (K, Wx) or (N, K, Wx)
        simcc_y (np.ndarray): y-axis SimCC in shape (K, Wy) or (N, K, Wy)

    Returns:
        tuple:
            - locs (np.ndarray): locations of maximum heatmap responses in shape
                (K, 2) or (N, K, 2)
            - vals (np.ndarray): values of maximum heatmap responses in shape
                (K,) or (N, K)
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

    # get maximum value across x and y axis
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
    """Modulate simcc distribution with Gaussian.

    Args:
        simcc_x (np.ndarray[K, Wx]): model predicted simcc in x.
        simcc_y (np.ndarray[K, Wy]): model predicted simcc in y.
        simcc_split_ratio (int): The split ratio of simcc.

    Returns:
        tuple: A tuple containing center and scale.
            - np.ndarray[float32]: keypoints in shape (K, 2) or (n, K, 2)
            - np.ndarray[float32]: scores in shape (K,) or (n, K)
    """
    keypoints, scores = get_simcc_maximum(simcc_x, simcc_y)
    keypoints /= simcc_split_ratio

    return keypoints, scores

# Persistent matplotlib state: built once, only data is updated per frame.
# Rebuilding the figure every frame (plt.close('all') + new figure) is what
# caused the flicker; keeping the artists lets the user drag/rotate freely.
_POSE3D_STATE = {}

def draw_3d_pose(kpts_3d: np.ndarray, scores: np.ndarray = None,
                 width: int = 640, height: int = 480, thr: float = 0.4):
    """Update a persistent 3D window with joints (17, 3) in pixel units.

    kpts_3d is world-space (x=horizontal, y=depth, z=up) in normalized
    units: the model input was kpts_2d / [1000, 1002], so the display
    coordinates reverse that scaling and remap the axes so the default
    view is a front view with Y up:

        display X = kpts_3d[:, 0] * 1000   (horizontal)
        display Y = kpts_3d[:, 2] * 1000   (up, world z)
        display Z = kpts_3d[:, 1] * 1002   (depth, world y)

    Note this only rescales the world frame to pixel magnitude; after
    camera_to_world the values are not the original 2D pixel positions.

    The 3D model itself outputs no confidence, so `scores` is the 2D
    RTMPose confidence of the corresponding COCO-17 point (same order
    as kpts_3d: 3D joint i <-> 2D point i). Points below `thr` (e.g. an
    arm not in frame, where 2D still emits a hallucinated coordinate)
    are drawn faint/gray and their index labels hidden; links touching
    a low-confidence joint are drawn gray dashed. Pass scores=None to
    draw everything normally.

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
        scores = np.asarray(scores, dtype=np.float64)
        if scores.ndim > 1:  # (N, 17) -> first person
            scores = scores[0]
        scores = scores[:len(pts)]
        if len(scores) < len(pts):
            scores = np.pad(scores, (0, len(pts) - len(scores)),
                            constant_values=1.0)
    else:
        scores = np.ones(len(pts))

    # Reverse the pre-model normalization and remap to X-right / Y-up / Z-depth.
    disp = np.empty_like(pts)
    disp[:, 0] = pts[:, 0] * 1000.0
    disp[:, 1] = pts[:, 2] * 1000.0
    disp[:, 2] = pts[:, 1] * 1002.0
    pts = disp

    # COCO-17 skeleton (the first 19 links of the 133-point skeleton).
    skeleton = [(15, 13), (13, 11), (16, 14), (14, 12), (11, 12), (5, 11),
                (6, 12), (5, 6), (5, 7), (6, 8), (7, 9), (8, 10), (1, 2),
                (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6)]
    link_colors = ['green'] * 7 + ['orange'] * 4 + ['cyan'] * 4 + ['red'] * 4

    state = _POSE3D_STATE
    fig = state.get('fig')
    if fig is None or not plt.fignum_exists(fig.number):
        plt.ion()
        fig = plt.figure(figsize=(width / 100, height / 100))
        ax = fig.add_subplot(111, projection='3d')
        lines = []
        for (a, b), color in zip(skeleton, link_colors):
            line, = ax.plot([0, 0], [0, 0], [0, 0],
                            color=color, linewidth=2)
            lines.append(line)
        # World axes from the origin (ground point); static, drawn once.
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
    for line, (a, b), color in zip(state['lines'], skeleton, link_colors):
        if a < len(pts) and b < len(pts):
            line.set_data_3d([pts[a, 0], pts[b, 0]],
                             [pts[a, 1], pts[b, 1]],
                             [pts[a, 2], pts[b, 2]])
            # A link is only trustworthy when both ends are.
            if ok[a] and ok[b]:
                line.set_color(color); line.set_alpha(1.0); line.set_linestyle('-')
            else:
                line.set_color('gray'); line.set_alpha(0.25); line.set_linestyle('--')
    scat = state['scat']
    scat._offsets3d = (pts[:, 0], pts[:, 1], pts[:, 2])
    scat.set_facecolors([(1.0, 0.0, 0.0, 1.0) if good else (0.6, 0.6, 0.6, 0.35)
                         for good in ok])
    scat.set_edgecolors([(1.0, 1.0, 1.0, 1.0) if good else (0.6, 0.6, 0.6, 0.35)
                         for good in ok])
    # Must be an ndarray: Path3DCollection stores it raw in _sizes3d and
    # indexes it with an np array during draw; a list raises TypeError.
    scat.set_sizes(np.array([40 if good else 12 for good in ok], dtype=np.float64))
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

    # 确保资源在使用完毕后能被释放
    try:
        frame_count = 0
        while True:
            # 捕获一帧图像
            ret, img = cap.read()
            if not ret:
                logger.warning('无法从摄像头捕获帧，可能是设备断开或视频结束。退出循环。')
                break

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

                  # 将 2D 像素坐标归一化到 1000x1002 空间 (参考 vision_engine_legacy.py)
                  kpts_2d_norm = kpts_2d_17 / [1000, 1002]

                  # 调用 3D 引擎获取结果
                  kpts_3d = pose_engine.update_and_infer(kpts_2d_norm)

                  # 4. 可视化 (2D)
                  # 这里是原来的 visualize 函数，它会画出你在 webcam.py 里加的那些标号
                  newimg = visualize(img, keypoints, scores, idx=idx, display_mode=True)

                  # 5. 展示 3D 结果：把对应 2D 点的置信度一并传入，
                  #    3D 模型本身无置信度，低分点在 3D 中弱化显示。
                  if kpts_3d is not None:
                      scores_17 = scores[0, :17] if scores.ndim == 3 else scores[:17]
                      draw_3d_pose(kpts_3d, scores=scores_17)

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
        cap.release()
        cv2.destroyAllWindows()
        logger.info('Webcam 资源已释放，程序退出。')

if __name__ == '__main__':
    # 启动命令sample：python webcam.py ./models/rtmposefullbody.onnx ./models/pretrained_h36m_detectron_coco.bin --camera_index 0
    main()