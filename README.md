# 工业图像异常检测与智能复核系统 V4.1

本地 Web 应用，支持单张与批量检测、F0 和 ICLRA 热力图对比、人工复核、历史导出和实验分析。适用 M²AD Bird 固定视角 view120。得分用于辅助排序，未经校准，不能自动放行。

## 运行条件
使用 Python 3.11。仓库只保存代码，运行前须在本地补齐获授权的模型、示例和归档。不要提交这些资源。

- 从原工程 03_演示系统/ICLRA 复制 backbone、demo、samples 三个目录及 manifest.csv、beta.csv、archive.csv.gz 到 model/。backbone 下需要 facebookresearch_dinov2_main 和 checkpoints/dinov2_vitb14_pretrain.pth。
- 从 07_验证集选优补充实验 复制 selection 目录到仓库根目录。路径由 models_config/config.json 配置。
- 在独立环境执行 python -m pip install -r requirements.txt，然后执行 python run.py。Windows 也可使用启动脚本。浏览器访问 http://127.0.0.1:8797 。本地记录保存在 data/，不随代码分发。
- 首次检测加载权重。一键单图示例的 ICLRA 得分约为 0.20254。验证集选出的 β=0.50 仅用于归档实验，在线推理为 β=0.10。

## 浏览器验收
另需安装 Chrome 和 Python 包 playwright。只在独立测试库运行 python tests/v41_acceptance.py，会产生测试批次与截图。可使用 INSPECTION_URL 指向另一个本地测试端口。

本项目包含 Python 推理服务，不适用纯静态网页托管。当前只用于本地演示。
