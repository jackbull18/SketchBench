# 全分片 Replay 生成

使用独立目录和 Python 3.12，安装 requirements.txt 及 curl、zstd 命令行工具。默认处理 001 至 128。可在不同机器指定不重叠区间。默认保留压缩初值和 ZIP，提前准备足够磁盘。每次新任务用空目录。同一目录不能并发处理同一分片。

    python full_replay.py run-full --workers 4
    python full_replay.py run-range --first 5 --last 8 --workers 2

脚本下载整片，检查已知前缀 SHA-256 和 zstd 完整性，遍历所有 JSON 中非空草图，不设每片 250、全样本 1341 等断言。原始数据按需下载和清理，在开始前自行放入的 NNN.zst 文件保留。完整 SHA-256 写入结果供复核。分片内序号从 1 开始，不截断超过 999 的序号。使用与 P0 相同的随机种子公式，种子不能作为跨分片唯一标识。来源用分片号和序号组成的字符串。

执行 residuals.evaluate、rank_probe.model 和 inspect，要求所有约束严格可检验、参考通过、变量数不超过 120、数值秩稳定。复用 p0.make 生成全局、局部、增量和尺寸扰动，p0_verify 复核，再调用 replay_preflight.export。仅保留通过当前规则的完整草图，不删约束。空或损坏 JSON 按文件统计，不计入非空草图。源数据中的原生约束类型必须在 P0 支持范围内。模型或复核抛出的数据异常单独记录，需检查 issues 文件后判断是否需重算。没有运行求解器。

每片输出 NNN.jsonl.gz、NNN.issues.jsonl、NNN.jsonl.json、Replay-NNN.zip 和 NNN.done.json。完成标志仅在 ZIP 通过 CRC 和数量复核后写入。相同命令复跑会核对已完成 ZIP 的摘要，若只完成初值生成则从该阶段继续。变更代码或输入后请使用新目录。超过磁盘预留阈值会暂停调度，清理空间后重新执行。汇总时检查 128 个不同分片的完成标志，逐片核对 cases 和 total。clean、review 定义见 [映射规则](REPLAY_PREFLIGHT.md)。

可选紧凑归档适用于大量小文件。下例逐项比对文件名与内容摘要，写入分片子目录并保留原 ZIP。请将分片解压到独立空间，避免不同分片的序号冲突。可用支持 zstd 的 tar 解包。

    python pack_replay.py run-full 1 run-packed
    tar --zstd -xf run-packed/Replay-001.tar.zst

公开仓库只存代码及汇总，初值、归档和异常明细留在本地。
