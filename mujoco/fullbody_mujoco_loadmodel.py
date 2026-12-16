import mujoco
import mujoco.viewer
import numpy as np
import time

print(f"Mujoco version: {mujoco.__version__}")
print(f"Viewer contents: {dir(mujoco.viewer)}")

# 直接使用相对路径，不需要写 D:\... 这一大串
# MODEL_PATH = "D:/android_manager/mujoco/model/testgroup/mjcf/testgroup.xml"
# MODEL_PATH = "D:/android_manager/mujoco/model/robot_structure_real_size/mjcf/robot_structure_real_size.xml"
MODEL_PATH = "D:/android_manager/mujoco/model/fullbody/mjcf/fullbody_mujoco_update.xml"

def main():
    # 2. 加载模型和数据
    model = mujoco.MjModel.from_xml_path(MODEL_PATH)
    # print(dir(model)) # 这会打印出模型对象所有可用的属性
    data = mujoco.MjData(model)

    # 修正后的代码：使用 model.nact 获取驱动器数量
    print(f"模型加载成功！总共有 {model.nactuator} 个可控驱动器 (Actuators)")

    # 3. 创建可视化窗口
    with mujoco.viewer.launch_passive(model, data) as viewer:
        print("仿真开始！按 'ESC' 键退出。")

        while viewer.is_running():
            # 4. 步进物理仿真
            mujoco.mj_step(model, data)

            # 5. 更新渲染
            viewer.sync()
            # 控制每秒的刷新频率 (0.01s 约为 100Hz)
            time.sleep(0.001)

if __name__ == "__main__":
    main()
