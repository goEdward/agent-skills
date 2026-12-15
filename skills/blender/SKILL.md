---
name: blender
description: 用户明确要求“使用 Blender”“用 blender”或指定 bpy 完成任务时自动调用，无需再次指定技能名。仅讨论安装、配置或使用方法时不启动程序。使用 Blender 和 bpy 在后台进行 3D 建模、产品白底图、多角度渲染、转台动画或批量导出。适用于生成或修改 .blend 场景、渲染图片和视频。
metadata:
  repository: https://github.com/goEdward/agent-skills
  source_path: skills/blender
---

# Blender 后台制作

更新本技能先读 [README](README.md#update)。

1. 核对素材、尺寸单位、输出规格与用途。区分实测尺寸和照片估计值。将脚本和输出保存在用户项目的新目录，保留原始文件。
2. 在项目中编写可复用的 bpy 脚本，显式设置单位、材质、相机、灯光和绝对输出路径。修改已有项目时先加载源文件并另存副本。只执行已审阅的脚本。
3. 在项目目录运行以下命令，将 SKILL_DIR 替换为本技能目录。macOS 使用 python3，Windows 使用 python。脚本参数通过 sys.argv 中 -- 之后的部分读取。

   python3 "SKILL_DIR/scripts/run.py" scene.py [参数]

4. 先低分辨率试渲染并查看图片，检查边缘裁切、比例、反光和背景。动画检查首、中、末帧，循环转台避免重复首帧。修正后再批量渲染。长动画先输出帧序列再编码。
5. 验证文件可读、像素尺寸与帧数，交付工程、脚本和成品链接，标明未经验证的细节。后台进程独立于打开的 GUI，读取已保存的版本。
