# BVH Parser 代码逻辑解析

此脚本用于解析 `.bvh` 动画文件，提取骨骼层级结构（Skeleton Hierarchy）和运动数据（Motion Data），并将其转化为适合机器人仿真（如 MuJoCo）使用的结构化数据。

## 核心功能模块

### 1. 基础数据解析 (Parsing Basics)
- **读取文件**：逐行读取 `.bvh` 文件。
- **关节提取**：识别 `ROOT` 或 `JOINT` 块。
    - **OFFSET**：提取关节相对于父节点的平移偏移（3D 坐标）。
    - **CHANNELS**：识别该关节包含的旋转或平移通道（例如 `Xposition`, `Yrotation` 等）。
- **End Site 处理**：识别 `End Site` 块（通常是末端执行器或手指），并为其生成唯一的名称（如 `RightFoot_EndSite`），同时确保其不包含运动通道。

### 2. 骨骼层级构建 (Hierarchy Building)
- **硬编码映射**：使用 `parent_map` 显式定义骨骼之间的父子关系。
- **树形结构构建**：根据 `parent_map`，将 `joint_map` 中的各个关节连接成一棵树。
- **根节点识别**：自动识别唯一根节点（通常是 `Hips`）。如果识别到多个根节点或孤立节点，脚本将报错。

### 3. 运动数据提取 (Motion Data Extraction)
- **MOTION 块**：定位文件中的 `MOTION` 标志。
- **数据清洗**：跳过 `MOTION` 后的前几行（通常是头部信息），将后续的所有行解析为浮点数矩阵 `motion_data`。
- **维度校验**：计算所有关节定义的总通道数，并与 `motion_data` 每帧的维度进行对比，确保数据对齐。

### 4. 验证与结构化输出 (Verification & Output)
- **深度优先搜索 (DFS) 索引分配**：通过 `walk_final` 函数对树结构进行递归遍历，为每个关节分配唯一的 `data_index`。这保证了运动数据在内存中的排列顺序与骨骼层级的拓扑顺序一致。
- **输出结果**：返回三项核心数据：
    1. **根节点对象** (`root_joint`)
    2. **全量关节字典** (`joint_map`)
    3. **原始运动矩阵** (`motion_data`)

## 关键数据结构
- `joint_map`: 一个字典，键为关节名称，值为包含以下信息的字典：
    - `offset`: `np.array` (3D 偏移)
    - `channels`: 列表 (通道名称)
    - `parent`: 指向父节点对象的引用
    - `children`: 指向子节点对象的列表
    - `data_index`: 在 `motion_data` 中的起始偏移位置

## 处理逻辑流
1. **解析阶段** $\rightarrow$ 2. **构建层级** $\rightarrow$ 3. **提取数据** $\rightarrow$ 4. **验证一致性** $\rightarrow$ 5. **索引分配** $\rightarrow$ 6. **返回结果**

## 返回结果示例 (Data Sample)

基于 `alpha_pose_kunkun_cut_single.bvh` 解析后的实际数据样例：

### 1. 根节点 (`root_joint`)
```python
{
    "name": "Hips",
    "offset": np.array([ 14.46818638,  90.37945557, -17.8318367 ]),
    "channels": ['Xposition', 'Yposition', 'Zposition', 'Zrotation', 'Xrotation', 'Yrotation'],
    "parent": None,
    "children": [ ... ],
    "data_index": 0
}
```

### 2. 全量关节字典 (`joint_map` 核心部分)
包含所有关节及其拓扑关系。数据索引是通过walkfinal 计算的，遍历root_joint下得到所有children
```python
{
    "Hips": {
        "name": "Hips",
        "offset": np.array([ 14.46818638,  90.37945557, -17.8318367 ]),
        "channels": ['Xposition', 'Yposition', 'Zposition', 'Zrotation', 'Xrotation', 'Yrotation'],
        "parent": None,
        "children": [ ... ],
        "data_index": 0  #数据索引
    },
    "Spine": {
        "name": "Spine",
        "offset": np.array([ 0.0, 24.38414192, 0.0]),
        "channels": ['Zrotation', 'Xrotation', 'Yrotation'],
        "parent": "Hips",
        "children": [ ... ],
        "data_index": 6  #数据索引
    },
    "RightUpLeg": {
        "name": "RightUpLeg",
        "offset": np.array([-14.46818638, 0.0, 0.0]),
        "channels": ['Zrotation', 'Xrotation', 'Yrotation'],
        "parent": "Hips",
        "children": [ ... ],
        "data_index": 3  #数据索引
    }
}
```

### 3. 原始运动矩阵 (`motion_data`)
数据形状为 `(Frame_Count, 51)`。
```python
# 示例：第一帧 (Frame 0) 的数据 (前 10 个通道)
[
    0.0, 1.245, -0.512,  0.102, 0.0, 0.0,   # Hips (6 channels（第0个数据开始（data_index）开始，向后数6个数据（channel）)
    0.0, 0.0, 1.0,        0.05, 0.1, 0.0,   # Spine (3 channels （第6个数据（data_index) 开始,向后数3个数据 （channel）)
    ...
]
```
