# 模型资产说明文档 (Models Asset Documentation)

本目录包含了用于机器人运动流水线 (motion_pipeline) 的核心深度学习模型权重。

## 1. 目标检测模型 (Object Detection)

### Pretrained rtmposefullbody
- **文件路径**: `rtmposefullbody.onnx`
- **作用**: 用于 **2D 姿态推理**。在获取 2D 关键点坐标后。
- **输入要求**: 
- **原始路径**: `D:\android_manager\kpt2pose\onnxruntime\rtmposefullbody.onnx`

### Pretrained H36M Detectron COCO
- **文件路径**: `pretrained_h36m_detectron_coco.bin`
- **作用**: 用于 **3D 姿态推理**。在获取 2D 关键点坐标后，该模型用于将 2D 关键点映射到 3D 空间坐标。
- **输入要求**: 基于 H36M 数据集训练的 3D 关键点序列。
- **原始路径**: `d:\android_manager\video_to_bvh\checkpoint\pretrained_h36m_detectron_coco.bin`


## 3. 使用说明
所有模型均支持 GPU 加速（CUDA）。在调用模型前，请确保：
1. 环境已安装 `torch` 且正确配置了 CUDA 驱动。
2. 模型输入分辨率必须与模型训练时的分辨率保持一致，否则会导致精度大幅下降或推理失败。

---
*最后更新于: 2026-12-23*
