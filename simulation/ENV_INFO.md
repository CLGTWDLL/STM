# Phase 1 仿真环境

- Conda 环境 `/home/lhh/miniconda3/envs/stm_sim`，使用 conda-forge 安装，无需 sudo。
- Python 3.14.10 · `/home/lhh/miniconda3/envs/stm_sim/bin/python`
- ngspice-41 · `/home/lhh/miniconda3/envs/stm_sim/bin/ngspice`
- conda 26.7.1 · `/home/lhh/miniconda3/condabin/conda`
- uv 0.12.23 (x86_64-unknown-linux-gnu) · 本阶段安装走 Conda。

| Python 包 | 版本 | 导入路径 |
| --- | --- | --- |
| numpy | 2.5.5 | `/home/lhh/miniconda3/envs/stm_sim/lib/python3.14/site-packages/numpy/__init__.py` |
| scipy | 1.18.1 | `/home/lhh/miniconda3/envs/stm_sim/lib/python3.14/site-packages/scipy/__init__.py` |
| matplotlib | 3.11.2 | `/home/lhh/miniconda3/envs/stm_sim/lib/python3.14/site-packages/matplotlib/__init__.py` |
| pandas | 3.1.1 | `/home/lhh/miniconda3/envs/stm_sim/lib/python3.14/site-packages/pandas/__init__.py` |
| fontTools | 4.69.1 | `/home/lhh/miniconda3/envs/stm_sim/lib/python3.14/site-packages/fontTools/__init__.py` |

## 中文绘图

Matplotlib 使用 Agg 后端。系统字体 `/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc` 的 face 2 是 `Noto Sans CJK SC`，从 TTC 单独注册简体中文字体，解析路径为 `/home/lhh/STM/sim_project/validation/matplotlib_cache/NotoSansCJK-Regular-2.otf`。
检测标题、坐标轴、图例、Unicode 负号和 ± 的字形，并将渲染缺字警告设为错误。科研图样式保留 Unicode 负号、STIX 数学字体与 300 dpi 导出。

[渲染验证图](validation/chinese_font_check.png) · [环境 JSON](data/environment.json)

用 `bash setup_env.sh` 安装或复验，配置定义在 `src/config.py`。
