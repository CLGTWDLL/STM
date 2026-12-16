# ngspice 兼容性适配

使用测试目录中的 .spiceinit 启用 set ngbehavior=ps。两份原始 TI 库的确切内容和 SHA-256 保存在 vendor_raw。用 src/prepare_ngspice_models.py 从原库重建适配副本及两个统一 diff。

ngspice 41 加载 PSpice 的 R_NOISELESS 模型后仍为这些内部电阻计入热噪声。适配采用 ngspice 的电阻实例选项 noisy=0 表达无热噪声的原意，去掉关联模型卡中的 T_ABS=-273.15。节点、器件电阻值、其他模型参数和厂商显式噪声源保持原样。验证脚本同时运行原库和适配副本的噪声台架。

[试验方法和结果](../../docs/model_verification.md)
