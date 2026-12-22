# SketchBench

[单目标结构去重与分层筛选](SCREENING.md) · [筛选脚本](screen_cases.py)

[全库分片转换](FULL.md) · [全库入口](full_replay.py)

[完整管线与分阶段复现](WORKFLOW.md) · [统一入口](pipeline.py)

[P0 到 2D Replay 转换与预检](REPLAY_PREFLIGHT.md)

[P0 未求解案例生成与独立复核](P0.md) · [验收统计](reports/p0.json)

[原始构型残差、外部假设与秩分析](RESIDUALS.md) · [矩形对照实验](rectangle_probe.py)

[引用与镜像轴复核](REFERENCES.md) · [专项统计](reports/references.json) · 运行 `python references.py` 复核原始分片。

[中文评估报告](ASSESSMENT.md) · [全量索引](reports/population.json) · [原始分片抽样](reports/audit.json) · [分片明细](reports/shards.csv)

基于 PrincetonLIPS/SketchGraphs 的二维几何约束数据评估。上游以 Git 子模块固定，原始数据单独缓存。Python 3.12、curl，建议 3 GB 可用磁盘和 4 GB 以上可用内存。命令在仓库根目录执行。

    git submodule update --init --depth 1
    python -m pip install -r requirements.txt
    python fetch.py raw
    python population.py
    python audit.py

fetch.py 通过 HTTP Range 获取两个完整索引，带 raw 时额外取 128 个分片前缀。缓存放在 data/audit。population.py 仅加载数值与定长标识数组，禁用 pickle。audit.py 流式读取原始 JSON，保留未解析引用标志。复跑后使用 git diff -- reports 核对摘要和哈希。分片校验失败时检查下载是否完整。报告中的样本有顺序偏差，不是全库随机样本。

## 2D Replay 静态校验

    python validate.py example.replay
    python validate.py cases
    python -m unittest test_validate -v

支持多个文件或目录，目录递归匹配 *.replay。每个文件报告首个错误及字段位置。返回码 0 表示全部通过，1 表示有失败，2 表示未找到文件。独立运行只需 Python 标准库和 rules.json。测试使用合成结构。

按规范写出格式严格检查 Solve / Drag、结果枚举、正浮点容差、18 类几何、36 类约束、变量和两类可回放方程。区分对象 ID、零基数组下标和帮助参数槽位。检查前向依赖、参数个数、部分参数类型、拖动目标、描述符、样条数组以及两份快照的类型与 ID 顺序。拒绝重复键、非有限数和不可回放的通用回调。不会执行表达式或调用引擎。

边界：历史格式可能被严格模式拒绝。未穷举所有可选字段、描述符内部参数上界、SolverContext 和扩展键。缺少 ID 时无法识别同类型对象互换。通过不能证明约束一致性、几何非退化、残差合格或实际加载成功。转换器接受 P0 子集，原始 SketchGraphs 需先完成筛选。

## 后续双引擎实验

比较框架的输入是 ingest.py 生成的 JSONL。共用 Replay 格式应在下阶段使用同一份经校验的文件，两个运行端分别回报文件摘要并核对。当前框架只记录输入 JSON 行的 SHA-256，尚未实现这一步。请在桥接程序就绪后再执行以下操作。
每行包含 id（文档、Part 和草图序号）、entities、constraints 和 issues。raw 保留每个对象的原始 Onshape 参数。refs 三元组分别为参数角色、零基实体下标和实体或子点字段。外部查询、未映射引用、重复标识、缺少局部引用的案例整体隔离，各原因有重叠。无约束草图也排除。通过筛选仍需检查尺寸表达式、构造线、镜像和多元约束的语义。components 是关联图连通分量数，不能推断刚性。

## 接入两端

复制 engines.example.json 为 engines.json，填写本机桥接程序命令数组。每个进程从 stdin 接收一张完整 JSON 草图，stdout 仅返回一个 UTF-8 JSON 对象，日志走 stderr。桥接程序应按 index 建立原始 ID 到引擎对象的映射，保留起终点、圆弧方向、构造属性和单位。不能完整转换则返回 {"status":"unsupported","reason":"..."}，求解失败用 failed。成功协议示例为虚构数据。

    {"status":"ok","full":false,"ms":1.2,"max_residual":1e-9,"dof":2,"redundancy":0,"largest_block":5,"remaining":[0,1]}

ms 仅记录引擎内部求解时间。max_residual 由桥接端按原约束复核，取长度误差除以 1 m、角度误差除以 1 rad 和无量纲误差中的最大值。full 表示分解后是否无需通用联立数值求解，无法观测填 null。remaining 为剩余约束对应的原始下标，改写后无法追溯则省略。largest_block 按最大联立块的标量未知数计，dof 含未固定的整体运动，redundancy 按冗余标量方程数计。无法统一口径的可选字段省略。建议附带版本、配置和分解事件，原样写入 pairs。

    python compare.py data/001.jsonl engines.json run01

输出目录必须新建。pairs.jsonl 保留两端结果和输入摘要。summary.json 的双位标识依次为 PSCS、DCM，1 表示通过。accepted 统计双方未报 unsupported 的尝试，超时及桥接错误单列状态并计为未通过，不能直接视作算法失败。full 只比较双方残差合格且分解状态已知的案例。gaps.jsonl 导出 full_01 的原始案例与结果。以剩余约束、引用角色和实体类型构造关联图，WL 哈希分桶后做精确同构校验。忽略尺寸值，保留角色次序，仅分组整个剩余图。大图同构可能较慢。测试替身仅验证协议。

注意：示例路径中的桥接程序未随仓库提供。测试仅以 Python 子进程模拟结果。
