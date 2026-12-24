# -*- coding: utf-8 -*-
"""ICLRA 工业图像异常检测 —— 核心算法包。

模块结构：
    - preprocessing：图像预处理与光度变换
    - feature_extractor：冻结 DINOv2 特征提取
    - adapter：线性残差适配器与双约束损失
    - anomaly_scoring：记忆库构建与 1-NN 异常评分
    - metrics：AUROC / AP 评价指标
    - dataset：数据集加载
    - config：全局配置
"""
