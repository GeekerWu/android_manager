import os
import time

from common.arguments import parse_args
from common.camera import * # 假设common.camera中的内容没有变化，但最好明确指出依赖关系
from common.generators import UnchunkedGenerator
from common.loss import *
from common.model import *
from common.utils import Timer, evaluate, add_path
import cv2
from numpy import *
import numpy as np
# 骨骼模型和关键函数导入 (H36M, OpenPose等)
from bvh_skeleton import openpose_skeleton, h36m_skeleton, cmu_skeleton, smartbody_skeleton

# --- 全局环境配置和元数据 ---
os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"  # 解决特定硬件上的CUDA设备顺序问题 (参见 issue #152)
os.environ["CUDA_VISIBLE_DEVICES"] = "0"

# 定义骨架的元数据: coco数据集，包含17个关节，并指定了左右侧对称的关节索引。
metadata = {'layout_name': 'coco', 'num_joints': 17, 'keypoints_symmetry': [[1, 3, 5, 7, 9, 11, 13, 15], [2, 4, 6, 8, 10, 12, 14, 16]]}

# 初始化路径，确保后续模块能找到必要的资源文件
add_path()


def ckpt_time(ckpt=None):
    """测量时间消耗的辅助函数。
    :param ckpt: 可选地传入检查点对象，用于计算时间差。
    :return: (耗时, 当前时间)
    """
    if not ckpt:
        return time.time()
    else:
        # 计算当前时间与加载检查点时间之差
        return time.time() - float(ckpt), time.time()

time0 = ckpt_time()

def get_detector_2d(detector_name):
    """
    根据传入的名称，返回对应功能的 2D 关键点检测函数。
    这是一个工厂模式实现，用于封装不同模型的初始化。
    :param detector_name: 所需的检测器名称 (如 'alpha_pose')
    :return: 一个可调用的函数，执行 2D 关键点生成。
    """
    def get_alpha_pose():
        # 从 alphapose 模块导入用于生成关键点的函数
        from joints_detectors.Alphapose.gene_npz import generate_kpts as alpha_pose
        return alpha_pose

    def get_hr_pose():
        # 从 hrnet 模块导入用于生成关键点的函数
        from joints_detectors.hrnet.pose_estimation.video import generate_kpts as hr_pose
        return hr_pose

    detector_map = {
        'alpha_pose': get_alpha_pose,
        'hr_pose': get_hr_pose,
        # 'open_pose': open_pose # 之前已注释掉的模块
    }

    # 检查并返回对应的检测器函数
    if detector_name not in detector_map:
        raise AssertionError(f'2D 检测器: {detector_name} 尚未实现!')
    return detector_map[detector_name]()


def main(args):
    """
    主函数：编排整个从视频到 BVH 的三维姿态估计和导出流程。
    它负责协调各个模块，处理数据流转的每一个关键步骤。
    :param args: 包含所有命令行参数的对象 (e.g., detector_2d, input_npz等)
    """
    # ========================= 第一步：检测 2D 关键点 =========================
    detector_2d = get_detector_2d(args.detector_2d)

    if not detector_2d:
        raise AssertionError('必须指定一个有效的 2D 检测器。')


    # 2D kpts 加载或生成 (根据输入是否为预计算的npz文件决定流程)
    if not args.input_npz:
        video_name = args.viz_video # 使用视频文件名作为原始输入标识符
        print(f"-> [Step 1/4] 开始运行 2D 检测器 ({args.detector_2d})，处理视频 {video_name}...")
        keypoints = detector_2d(video_name) # 调用检测器，获取所有帧的 (x, y) 坐标序列
    else:
        # 如果输入的是预计算好的NPZ文件，直接加载关键点数据
        print("-> [Step 1/4] 从 pre-computed NPZ 文件加载 2D keypoints...")
        npz = np.load(args.input_npz)
        keypoints = npz['kpts']  # 格式: (帧数 N, 关键点数量 J, 坐标维度 2)


    # ========================= 第二步：从 2D 到 3D 的姿态估计 =========================
    print("-> [Step 2/4] 开始执行时间序列模型 (Temporal Model)，进行 2D -> 3D 提升...")
    
    keypoints_symmetry = metadata['keypoints_symmetry']
    kps_left, kps_right = list(keypoints_symmetry[0]), list(keypoints_symmetry[1])
    joints_left, joints_right = list([4, 5, 6, 11, 12, 13]), list([1, 2, 3, 14, 15, 16])

    # 对关键点进行坐标规范化：将原始像素坐标缩放到标准化的空间范围 (W=1000, H=1002)
    keypoints = normalize_screen_coordinates(keypoints[..., :2], w=1000, h=1002)

    # 初始化 3D 时间模型 (Temporal Model) - 这是核心的姿态估计网络
    model_pos = TemporalModel(17, 2, 17, filter_widths=[3, 3, 3, 3, 3], causal=args.causal, dropout=args.dropout, channels=args.channels,
                              dense=args.dense)

    if torch.cuda.is_available():
        model_pos = model_pos.cuda() # 如果有GPU，则转移模型到GPU上

    # 记录并测量加载模型的耗时 (性能分析环节)
    ckpt, time1 = ckpt_time(time0)
    print('-------------- 加载数据（2D -> 3D）花费了 {:.2f} 秒'.format(ckpt))

    # 加载预训练的权重模型
    # print('args checkpoint :',args.checkpoint,'args resume:', args.resume ,'args evaluate:', args.evaluate)
    #  args.checkpoint 是模型权重的目录 （checkpoint），args.resume (为空) ， args.evaluate 是具体的权重文件名 （pretrained_h36m_detectron_coco.bin）
    chk_filename = os.path.join(args.checkpoint, args.resume if args.resume else args.evaluate)
    print('加载检查点:', chk_filename)
    try:
        checkpoint = torch.load(chk_filename, map_location=lambda storage, loc: storage) # 将本地路径映射到存储器
        model_pos.load_state_dict(checkpoint['model_pos'])

        ckpt, time2 = ckpt_time(time1)
        print('-------------- 加载 3D 模型花费了 {:.2f} 秒'.format(ckpt))
    except FileNotFoundError:
        print("!!! 错误：无法找到模型检查点文件，请检查路径和参数。")
        return


    # 推理执行 (核心计算步骤)
    receptive_field = model_pos.receptive_field()
    pad = (receptive_field - 1) // 2  # 计算需要两侧的填充量
    causal_shift = 0

    print('-> [Step 2/4] 开始执行 3D 模型推理...')
    input_keypoints = keypoints.copy()
    print(f"-> 输入关键点形状: {input_keypoints.shape} , sample:{input_keypoints[0]}, pad: {pad}, causal_shift: {causal_shift} ,augment: {args.test_time_augmentation}")
    gen = UnchunkedGenerator(None, None, [input_keypoints],
                             pad=pad, causal_shift=causal_shift, augment=args.test_time_augmentation,
                             kps_left=kps_left, kps_right=kps_right, joints_left=joints_left, joints_right=joints_right)
    # evaluate 函数执行模型前向传播，得到 3D 坐标序列 (prediction)
    prediction = evaluate(gen, model_pos, return_predictions=True)
    print(f"-> 3D 推理输出形状: {prediction.shape} , sample:{prediction[0]}")

    # ========================= 第三步：坐标系转换与校准 =========================
    print("-> [Step 3/4] 开始进行世界坐标系转换和基线对齐...")

    # (1) 将相机坐标系 (Camera Coordinate System) 的预测点转换为全局世界坐标系
    rot = np.array([0.14070565, -0.15007018, -0.7552408, 0.62232804], dtype=np.float32)
    prediction = camera_to_world(prediction, R=rot, t=0)

    # 将预测的Z值减去整个序列中的最小值，重新校准（重置高度基线到零点）
    prediction[:, :, 2] -= np.min(prediction[:, :, 2])


    # ========================= 第四步：输出编码与保存 (Output Encoding) =========================
    print("-> [Step 4/4] 开始执行多格式 BVH 骨骼编码和可视化...")

    # 保存原始的、经过变换的三维点云数据 (.npy文件)
    np.save('outputs/test_3d_output.npy', prediction, allow_pickle=True)

    # 将预测的3D点从相机坐标系转换到世界坐标系，并输出到标准BVH格式。
    write_standard_bvh(args.viz_output, prediction)

    # 将预测的3D骨骼点转换为SmartBody需要的特定BVH格式 (包含Y/Z轴交换)。
    write_smartbody_bvh(args.viz_output, prediction)


    anim_output = {'Reconstruction': prediction} # 用于视频渲染
    input_keypoints = image_coordinates(input_keypoints[..., :2], w=1000, h=1002)

    # 第二次时间测量，用于计算推理过程的耗时
    ckpt, time3 = ckpt_time(time2)
    print('-------------- 生成重构 3D 数据花费了 {:.2f} 秒'.format(ckpt))


    if not args.viz_output:
        args.viz_output = 'outputs/outputvideo/alpha_result.mp4'

    # （可选）生成输出视频（未在代码中激活，但注释说明保留其功能）
    # render_animation(...)


    ckpt, time4 = ckpt_time(time3)
    print('总运行耗时: {:2f} 秒'.format(ckpt))


def inference_video(video_path, detector_2d):
    """
    高层封装函数：执行完整的视频到 2D 点 -> 3D 点 -> BVH 的流程。
    :param video_path: 输入视频文件的相对路径 (e.g., outputs/inputvideo/kunkun_cut.mp4)
    :param detector_2d: 使用的 2D 检测器名称 ('alpha_pose', 'hr_pose')
    :return: None
    """
    # 解析命令行参数，获取运行所需的配置信息
    args = parse_args()
    
    # 根据视频路径确定输出目录和文件名
    args.detector_2d = detector_2d
    dir_name = os.path.dirname(video_path)
    dir_name_split = dir_name[:dir_name.rfind('/')]
    new_dir_name = os.path.join(dir_name_split,'outputvideo')

    basename = os.path.basename(video_path)
    # 提取不带扩展名的视频名
    video_name = basename[:basename.rfind('.')]

    args.viz_video = video_path # 设置当前正在处理的视频路径
    # 设置本次推理的输出文件路径和检测器名称
    args.viz_output = f'{new_dir_name}/{args.detector_2d}_{video_name}.mp4'


    with Timer(video_path):
        main(args)


def modify_video_frame_rate(videoPath,destFps):
    """
    修改视频的帧率 (FPS)。
    :param videoPath: 原始视频路径。
    :param destFps: 目标帧率。
    :return: 修改后的视频文件路径。
    """
    dir_name = os.path.dirname(videoPath)
    basename = os.path.basename(videoPath)
    video_name = basename[:basename.rfind('.')]
    # 为避免覆盖，修改文件名以区分不同FPS版本
    video_name = video_name + "modify_frame_rate"
    resultVideoPath = f'{dir_name}/{video_name}.mp4'

    videoCapture = cv2.VideoCapture(videoPath) # 打开原始视频捕获对象

    fps = videoCapture.get(cv2.CAP_PROP_FPS)
    if fps != destFps:
        # 获取原图的尺寸信息
        frameSize = (int(videoCapture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(videoCapture.get(cv2.CAP_PROP_FRAME_HEIGHT)))

        # 初始化视频写入器，设置目标帧率和分辨率
        videoWriter = cv2.VideoWriter(resultVideoPath,cv2.VideoWriter_fourcc('m','p','4','v'),destFps,frameSize)

        i = 0;
        print('--- 开始转换视频帧率 ---')
        while True:
            success,frame = videoCapture.read() # 读取下一帧
            if success:
                i+=1
                # 打印进度信息，方便用户了解处理状态
                print('正在转换到第%d帧...' % i)
                videoWriter.write(frame) # 将当前帧写入新文件
            else:
                print('视频帧转换结束')
                break
        return resultVideoPath


def write_3d_point(outvideopath, prediction3dpoint):
    """
    将三维点云数据转换为一系列文本文件，便于进一步处理。
    输出路径：outputs/outputvideo/{detector}_{name}/3dpoint/<frame>.txt
    :param outvideopath: 最终的带Detector和视频名的路径 (用于确定子目录)
    :param prediction3dpoint: 从模型推理得到的 3D 关键点序列 (形状为帧数 x 关节数 x 3)
    """
    dir_name = os.path.dirname(outvideopath)
    basename = os.path.basename(outvideopath)
    video_name = basename[:basename.rfind('.')]

    frameNum = 1

    for frame in prediction3dpoint: # 遍历每一帧的 3D 点云数据
        outfileDirectory = os.path.join(dir_name, video_name, "3dpoint");
        # 创建输出目录，如果不存在
        if not os.path.exists(outfileDirectory):
            os.makedirs(outfileDirectory)
        outfilename = os.path.join(dir_name, video_name, "3dpoint", f"3dpoint{frameNum}.txt") # 构造唯一的文件名
        file = open(outfilename, 'w')
        frameNum += 1

        for point3d in frame:
            # 标准输出格式 (X, Y, Z)：遵循其原始的相机坐标系（或世界坐标系）
            # （2）未进行任何轴向转换的直接输出：Z轴向上，X向右，Y向前
            str = '{},{},{}\n'.format(point3d[0], point3d[1], point3d[2])
            file.write(str)
        file.close()


def write_standard_bvh(outbvhfilepath, prediction3dpoint):
    """
    将三维关键点转换为标准的 BVH 格式，用于 Human-3.6M 标准骨骼。
    输出路径：outputs/outputvideo/{detector}_{name}/bvh/<name>.bvh
    :param outbvhfilepath: 最终的带Detector和视频名的路径
    :param prediction3dpoint: 预测的三维关键点序列
    """

    # 放大坐标值100倍，用于保持骨骼文件的可读性或适配特定的BVH标准
    for frame in prediction3dpoint:
        for point3d in frame:
            point3d[0] *= 100
            point3d[1] *= 100
            point3d[2] *= 100

            # 注意：在计算过程中，原始代码注释掉了轴向交换的逻辑。此处遵循原逻辑结构。
            # X = point3d[0], Y = point3d[1], Z = point3d[2]
            # 为了避免重复变换，当前采用不进行额外转换（仅放大）的做法

    dir_name = os.path.dirname(outbvhfilepath)
    basename = os.path.basename(outbvhfilepath)
    video_name = basename[:basename.rfind('.')]
    # 构造完整的输出BVH文件名和目录
    bvhfileDirectory = os.path.join(dir_name, video_name, "bvh")
    if not os.path.exists(bvhfileDirectory):
        os.makedirs(bvhfileDirectory)
    bvhfileName = os.path.join(dir_name, video_name, "bvh", f"{video_name}.bvh")

    # 使用H36M骨骼结构库进行转换，确保输出符合标准格式
    human36m_skeleton = h36m_skeleton.H36mSkeleton()
    human36m_skeleton.poses2bvh(prediction3dpoint, output_file=bvhfileName)


def write_smartbody_bvh(outbvhfilepath, prediction3dpoint):
    """
    将三维关键点转换为 SmartBody 所需的特定 BVH 格式。
    该转换需要进行明确的坐标轴交换：(-X, Z, Y)。
    输出路径：outputs/outputvideo/{detector}_{name}/bvh/<name>.bvh
    :param outbvhfilepath: 最终的带Detector和视频名的路径
    :param prediction3dpoint: 预测的三维关键点序列
    """

    # 注意：原代码中，这里的坐标放大步骤被注释了。
    # 为保持逻辑不变性，只处理核心的轴向变换。
    for frame in prediction3dpoint:
        for point3d in frame:
            X = point3d[0] # 原 X 坐标
            Y = point3d[1] # 原 Y 坐标
            Z = point3d[2] # 原 Z 坐标

            # SmartBody 需要的特殊轴向变换：(-X, Z, Y)
            point3d[0] = -X
            point3d[1] = Z
            point3d[2] = Y

    dir_name = os.path.dirname(outbvhfilepath)
    basename = os.path.basename(outbvhfilepath)
    video_name = basename[:basename.rfind('.')]
    # 构造完整的输出BVH文件名和目录
    bvhfileDirectory = os.path.join(dir_name, video_name, "bvh")
    if not os.path.exists(bvhfileDirectory):
        os.makedirs(bvhfileDirectory)
    bvhfileName = os.path.join(dir_name, video_name, "bvh", f"{video_name}.bvh")

    # 使用 SmartBody 骨骼结构库进行转换，输出特殊格式的BVH
    SmartBody_skeleton = smartbody_skeleton.SmartBodySkeleton()
    SmartBody_skeleton.poses2bvh(prediction3dpoint, output_file=bvhfileName)


if __name__ == '__main__':
    # 示例运行：使用 AlphaPose 检测器处理名为 kunkun_cut.mp4 的视频，执行整个流程。
    # inference_video('outputs/inputvideo/kunkun_cut.mp4', 'alpha_pose')
    # inference_video('outputs/inputvideo/walk.mp4', 'alpha_pose')
    inference_video('outputs/inputvideo/kunkun_cut_one_second.mp4', 'alpha_pose')
    # inference_video('outputs/inputvideo/test.mp4', 'alpha_pose')