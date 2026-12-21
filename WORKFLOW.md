# SketchBench · 从 SketchGraphs 到未求解的 Replay

目标是给 PSCS 与 DCM 同一份有约束违反、同时有已知可行构型的输入。保留模型的原约束及目标尺寸，只改变几何初值。静态校验结束后即停止。所有数量来自当前固定样本。

## 1. 操作入口

在仓库根目录使用 Python 3.12。在线获取还需要 curl 和支持 HTTP Range 的上游服务。每次指定一个不存在的输出目录，失败时保留现场。不要复用半成品作为正式结果。

```sh
python -m pip install -r requirements.txt
python -m unittest
python pipeline.py run01
```

默认从下载开始，生成三套 ZIP。已有数据时按下表任选一行。--input 指向含 data/ 和 reports/ 的上一次运行根目录，默认仓库根目录。--sets 只控制导出集合，选 smoke 仍会完成上游全批次造例。

| 从哪里开始 | 命令 | 需要的输入 |
|---|---|---|
| 原始分片缓存 | python pipeline.py run02 --start clean --input run01 | data/audit 下 128 个 zst 前缀 |
| 清洗后的模型 | python pipeline.py run03 --start generate --input run01 | data/p0_sources.jsonl |
| 独立复核 | python pipeline.py run04 --start verify --input run01 | 上一行输入、data/p0.jsonl.gz 和 reports/p0_attempts.csv |
| 只生成冒烟包 | python pipeline.py run05 --start export --input run01 --sets smoke | data/smoke.jsonl.gz |

只导出时可选择 smoke、focused、p0 中的一项或多项。此模式信任已有初值的 P0 验收记录，只重做 Replay 校验。固定版本用仓库 reports/audit.json 核对分片，不要先覆盖该文件。population.py、audit.py、references.py 是独立统计和诊断工具，旧版 ingest.py 与 compare.py 不参与此管线。

## 2. 数据清洗

| 脚本 | 处理 | 输出及基线数量 |
|---|---|---|
| fetch.py raw | 按字节范围获取索引和分片前缀 | data/audit，128 个分片各取前 250 个非空草图，共 32,000 张 |
| residuals.py | 校验分片哈希，解析引用、角色、单位和尺寸，按整图筛选 | data/eligible.csv，1,440 张 |
| rank_probe.py | 保留点、线段、整圆，限制 120 个标量变量，排除镜像及非最小长度模式，检查数值秩 | data/rank_cases.csv，1,341 张 |
| p0_sources.py | 再验原约束，保存原始草图哈希、参考向量、尺度、连通分量与约束 | data/p0_sources.jsonl，1,341 行 |
| p0.py | 检查完整几何，排除含零长度线段的 010-085 | 1,340 张参与扰动，排除项保留空案例列表 |

32,000 是前缀样本，不能按比例外推全库。外部引用不补原点，不删除不支持的约束来凑完整模型。1,927 张有约束且全部可计算，1,923 张逐项通过，排除抑制后 1,915 张，再排除方向或分支放宽后为 1,440 张。数值秩稳定不要求满秩，欠约束和行依赖模型仍可进入实验。当前提取脚本固定检查 1,341 行，扩大抽样时须同步调整样本清单和数量断言。

## 3. 生成未求解状态

每个来源以分片号和非空草图序号定位，均从 1 开始。reference 按实体顺序拼接点坐标、线段两端坐标、圆心及半径。随机种子为 5249 加去掉连字符的来源编号。相同初值的精确回放优先使用存档，SVD 与浮点实现可能影响重新生成的结果。

| 方式 | 如何构造 initial | 尝试 | 通过 |
|---|---|---:|---:|
| 全局 | 每图 3 组方向，每组用 0.1%、1%、5%、10%、30% 五档尺度扰动全部变量 | 20,100 | 19,319 |
| 局部 | 同样五档，只改一个被引用的实体 | 20,100 | 19,099 |
| 增量 | 暂时移除一条几何约束，移动后恢复原约束 | 10,352 | 10,078 |
| 尺寸 | 释放长度或直径，以新构型量出旧尺寸，再恢复原目标值 | 1,249 | 1,243 |

尺度取线段长度与圆半径的中位数，纯点用包围盒最大边长并设下限。后两种方式把目标梯度投影到保留约束 Jacobian 的零空间，用奇异向量选方向，依次尝试 5%、1%、0.1%，每档最多 8 步最小二乘校正。最终只允许指定目标超差。这是编辑后的整图快照，不含交互历史或内核缓存。

p0_verify.py 重新计算几何残差，核对来源、变化实体、违反项、尺寸编辑前可行性及尝试总数。参考及保留项误差上限 1e-7，初值峰值至少 1e-5。51,801 次尝试通过 49,739 次，写入 data/p0.jsonl.gz。生成器先写文件，复核失败时整批不可交付。按输入精确去重为 49,708 种，配对实验保留重复。详见 [P0](P0.md)。

p0_select.py 从指定单目标的 11,321 例中选择关联图连通、实体至少 10 个且约束至少 11 条的 1,118 例作为 focused，再按来源各取一例，优先覆盖稀有目标，得到 40 例 smoke。两个子集均在 Replay 校验前选择。

## 4. 转换和验收

replay_preflight.py 使用 initial 和原目标约束生成 Solve。Output 深复制 Input，Result 为 Unknown，参考坐标不写入文件。单位为米。线段拆为两个点、一条单位方向直线、两条点线重合。圆增加圆心点及点圆同心。两点水平、竖直分别沿 Y、X 写零值 DirectionDistance2D。原约束顺序不变，辅助约束追加。详见 [映射表与检查规则](REPLAY_PREFLIGHT.md)。

先做 JSON 往返和 validate.py 结构校验，再从序列化对象下标重算残差。线性容差 1e-8，角度容差 1e-11。方向用单位向量误差近似小角度，直径改按半径检查。辅助约束超差直接中止。参考通过、初值有超差且超差集合与 P0 完全一致才进入 clean，其余进入 review。这里不重复要求峰值达到 1e-5。

| 包 | 总数 | clean | review | clean 中指定单目标 |
|---|---:|---:|---:|---:|
| Replay-smoke.zip | 40 | 39 | 1 | 39 |
| Replay-focused.zip | 1,118 | 1,076 | 42 | 1,076 |
| Replay-p0.zip | 49,739 | 49,501 | 238 | 11,148 |

三包嵌套，不累加。用 ZIP 内 index.jsonl 的 file 查来源、method、target、expected 和 observed，约束下标从 0 开始。例如 smoke 的 review/00006.replay 来自 079-014，预期只有第 2 号约束超差，新口径下第 4 号也超差。跨包不要靠文件名配对。全局和局部的 target 为空，即便仅一条超差也不计入指定单目标。

## 5. 交付检查

统一入口核对 ZIP CRC、文件清单和数量。成功后生成 reports/replay_preflight.json 及 SHA256SUMS。压缩时间戳会影响文件摘要，跨次复现可对照 reports/p0.json 的 uncompressed_hash 和逐条 Replay 内容。修改映射时从 export 开始，修改扰动时从 generate 开始，修改原始引用或几何解析时从 clean 开始。

建议先以冒烟包的 clean 目录 验证加载，再用 focused 包的 clean 目录 比较单目标恢复。两端应读取字节相同的文件，独立复核原约束、辅助约束和退化状态，再比较分解、迭代、分支与耗时。按来源分组汇总，允许不同合法解。现有输出没有 PSCS 或 DCM 的求解结论。
