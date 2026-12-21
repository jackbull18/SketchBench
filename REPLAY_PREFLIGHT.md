# P0 到 Solve Replay

在项目根目录使用已有 P0 压缩输入。目标 ZIP 必须不存在。

    python replay_preflight.py data/smoke.jsonl.gz smoke.zip
    python replay_preflight.py data/focused.jsonl.gz focused.zip
    python replay_preflight.py data/p0.jsonl.gz p0.zip

仅支持经过 P0 验证的点、线、圆及其约束子集。每个初值生成一份文件，以米为单位。Input 采用初始坐标和目标尺寸，Output 深复制 Input，Result 为 Unknown。参考解只用于离线核对。

每段使用两个独立 Point2D、一条 Line2D 和两条 Incidence2D。直线以起点定位，方向由起点指向终点并归一化。长度、中点、等长引用端点，方向与点线重合引用无限直线。每圆增加一个 Point2D 与一条 Concentricity2D。圆心引用复用这个点。两点水平与竖直分别沿 Y 和 X 使用零值 DirectionDistance2D。原约束顺序保留，辅助约束追加在末尾。

线性容差 1e-8，角度容差 1e-11。方向检查用单位向量的正交分量、叉积或点积近似小角误差。直径按半径残差检查。逐文件 JSON 往返、结构校验和辅助约束检查。clean 要求参考解满足容差，初始超差集合非空且与 P0 标签完全一致。其余文件归入 review。未额外要求最大误差达到旧版 1e-5。index.jsonl 提供源编号、方法、零基目标和预期及实际超差下标。summary.json 的 source_rows 按非空输入行统计，子集中同一模型可重复。详见 [汇总](reports/replay_preflight.json)。

静态残差仅用于筛选。尚未调用求解器验证读取、内部容差或收敛。求解后需重新检查端点是否塌缩、辅助约束是否满足。
