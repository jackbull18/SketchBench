# SketchBench 单目标结构筛选

从公开版本 dataset-v1.0 的 001–004 和 dataset-v1.1 的 005–128 中读取已发布的 Replay。只筛选 clean 中 target 非空的增量约束和尺寸驱动案例，不重新扰动或修改输入。未调用 PSCS 或 DCM。

## 使用

先解压 120 例，核对两个内核的导入、Solve 状态和独立残差，再用 1,200 例横向比较。最大包每种入选结构一例，三个包嵌套，统计时不要相加。文件以来源编号和零基目标下标命名。运行时将同一份字节交给两端。Output 是初值副本。坐标单位为米，线性容差 1e-8，角度容差 1e-11。

## 怎么筛

1. 每份至少 11 条原始约束。沿辅助点线重合、点圆同心将端点和圆心归回所属实体，要求至少 10 个原始实体，全部实体及原约束构成一个连通分量。
2. 结构去重使用完整 Replay 的几何与约束二部图。颜色包含几何类型、约束类型、原始或辅助来源。区分两点水平与两点竖直、中点角色及等长约束的两对端点。端点可对换但连接必须一致。用 igraph BLISS 求规范标号，将规范图序列化后计算 SHA-256。忽略原始编号、坐标、目标值、哪条约束当前未满足。相同拓扑在不同尺寸、分支或病态程度下可能表现不同，去重会舍弃这类数值差异。
3. 每个来源同一目标类型先按来源与文件路径摘要选一个候选。同结构、同目标类型再次按摘要择一，避免总取编号靠前的分片。均衡子集要求关联图至少有一个独立环。按可选结构数由少到多分配，12 类目标各选 10 或 100 例，结构全局互斥。以 11–19、20–29、30 及以上三档原约束数为分层，目标比例为 2、3、5。档内优先较大双连通分量、较多约束类型与较多环。某档不足时由其他档补齐。全覆盖子集再按已选次数少的目标优先补齐剩余结构。
4. 对交付的每份输入重新执行结构校验、容差复核、单目标检查和结构指纹回算。检查压缩包 CRC 与原文件 SHA-256 一致性。静态通过仅说明输入符合筛选条件。源模型的参考构型验收结果来自原发布清单。

## index.csv

- file、source、original_zip、original_path 用于定位，file_sha256 可核对原始文件。
- method 为 incremental 或 dimension。kind 为目标约束。PointH 和 PointV 为两点水平、竖直。Distance 是端点长度，Radius 是直径转换后的半径。Incidence 包含不同重合关系。signature 标注目标实际参数类型。
- target 为 Input.constraints 的零基下标。entities 和 constraints 不含额外创建的辅助对象、辅助约束。
- cycles 为归并端点后的实体与约束关联图独立环数。largest_block_nodes 是最大双连通分量内实体和约束节点数之和。kinds 为原约束类型数。target_disconnects 表示去除目标约束节点后原实体是否不再连通。图指标用于结构分层，不能推出自由度、数值难度或内核实际分解块大小。
- target_over_tol 和 others_over_tol 分别为目标与其余项最大残差相对各自容差的倍数。目标大于 1，其余不超过 1。
- structure_sha256 是忽略数值的结构指纹。各源包 SHA-256 见发布清单。

原始数据 https://github.com/PrincetonLIPS/SketchGraphs
发布版本 https://github.com/jackbull18/SketchBench/releases

## 重现流程

在仓库根目录运行，使用 Python 3.12、curl 和新目录。默认下载约 19.84 GB，每片在校验后保留候选，再释放本次下载的临时副本。已有全部 ZIP 和两份总清单时可加 --cache 指向同一目录，原文件只读。BLISS 规范标号可能随软件版本改变，复现时使用下列版本。

    python -m pip install -r requirements.txt igraph==1.0.0 orjson==3.13.0
    python screen_cases.py run-selection --workers 4

结果在 run-selection/results。使用资料时请另行核对原数据授权。该脚本仅适配已发布的两个版本。
