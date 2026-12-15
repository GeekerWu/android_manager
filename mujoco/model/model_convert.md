创建mjcf文件夹，之后复制urdf文件到mjcf文件夹下面增加配置文件的头，放到robot下面：

<robot
  name="fullbody">
  <mujoco>
    <compiler meshdir="../meshes/" balanceinertia="true" discardvisual="false" />
  </mujoco>


把对应的stl的模型文件路径修改如下参考：

<geometry>
    <mesh
    filename="package://fullbody.SLDASM/meshes/base_link.STL" />
</geometry>
修改后：
<geometry>
    <mesh
    filename="../meshes/right_leg_roll_Link.STL" />
</geometry>

参考命令行Terminal执行命令如下：
(base) PS D:\mujoco-3.17.0-windows-x86_64\bin> .\compile.exe D:\android_manager\mujoco\model\fullbody\mjcf\fullbody_mujoco.urdf D:\android_manager\mujoco\model\fullbody\mjcf\fullbody_mujoco.xml 
Done.