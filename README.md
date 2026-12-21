# SketchBench

[中文评估报告](ASSESSMENT.md) · [全量索引](reports/population.json) · [原始分片抽样](reports/audit.json) · [分片明细](reports/shards.csv)

基于 PrincetonLIPS/SketchGraphs 的二维几何约束数据评估。上游以 Git 子模块固定，原始数据单独缓存。Python 3.12、curl，建议 3 GB 可用磁盘和 4 GB 以上可用内存。命令在仓库根目录执行。

    git submodule update --init --depth 1
    python -m pip install -r requirements.txt
    python fetch.py raw
    python population.py
    python audit.py

fetch.py 通过 HTTP Range 获取两个完整索引，带 raw 时额外取 128 个分片前缀。缓存放在 data/audit。population.py 仅加载数值与定长标识数组，禁用 pickle。audit.py 流式读取原始 JSON，保留未解析引用标志。复跑后使用 git diff -- reports 核对摘要和哈希。分片校验失败时检查下载是否完整。报告中的样本有顺序偏差，不是全库随机样本。
