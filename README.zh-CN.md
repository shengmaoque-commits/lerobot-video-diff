# LeRobot Video Diff · 机器人数据集视频映射对比

[English](README.md) · [下载交互报告](https://github.com/shengmaoque-commits/lerobot-video-diff/raw/refs/heads/main/examples/ur5/report.html) · [28 条变动](examples/ur5/changes.csv) · [全部 3,000 条对照](examples/ur5/per_episode.csv)

**合并数据集修复前，核对每条轨迹是否指向有效的视频片段。** 支持直接对比 Hugging Face 上同一公开数据集的两个提交，或本地两个快照。可检查越界、未分配帧、重复分配和原本正常却被改动的片段。工具只读输入，无需模型、GPU 或 LeRobot 训练环境。

![第 40 条轨迹的文件索引与帧范围对比](examples/preview.png)

## 总帧数对得上，为什么还会读取失败？

[Berkeley Autolab UR5](https://huggingface.co/datasets/lerobot/berkeley_autolab_ur5) 有 1,000 条轨迹、3 路相机和 31 个视频文件，每路均为 97,939 帧。旧版的第 40 条轨迹在其中一路相机上请求文件 0 的 `[3839, 3953)`。该文件恰好有 3,839 帧，最后一帧下标是 3,838。修复提案把这 114 帧改到文件 1 的 `[0, 114)`。

我们独立核对了 [LeRobot #5039](https://github.com/huggingface/lerobot/issues/5039) 与[数据集修复提案](https://huggingface.co/datasets/lerobot/berkeley_autolab_ur5/discussions/3)对应的两个固定版本，31 个 MP4 的对象标识与大小均相同。

| 检查项 | 原始版本 | 修复提案 |
| --- | ---: | ---: |
| 越界的轨迹与相机组合 | 28 | 0 |
| 未分配的相机帧 | 2,721 | 0 |
| 重复分配的帧次数 | 0 | 0 |
| 原本有效且被改到另一有效位置的组合 | — | 0 |

其中 25 处涉及 `image_with_depth`，3 处涉及 `image`。其余 2,972 个组合保持不变。视频总大小约为 15.48 GB，读取 MP4 样本表所需的视频字节区间合计约为 **1.94 MB**。此数字不含目录、元数据、传输开销和重试流量。

## 运行

使用 Python 3.10 及以上版本。从 GitHub 安装，运行离线合成示例。

```powershell
python -m pip install git+https://github.com/shengmaoque-commits/lerobot-video-diff.git
lerobot-video-diff --demo --out demo-report
```

打开 `demo-report/report.html`，按轨迹编号、相机和状态筛选。示例只包含合成的 Parquet 行和 MP4 样本表。每次请使用新输出目录。

复核上面的公开案例需要联网，必须使用完整提交号。

```powershell
lerobot-video-diff --hub lerobot/berkeley_autolab_ur5 --base c4e26a697fc4c04776b0558f83e563d14be0109f --head 4d00d96130dbf01663629b4c3ca61d9feb97612c --out ur5-report
```

本地快照比较可离线运行。本地模式为确认两版 MP4 内容一致，会顺序读取文件计算 SHA-256，不解码视频。输出目录须位于两个输入目录之外。

```powershell
lerobot-video-diff --local ./before ./after --out review-report
```

## 如何判断结果

- 返回 0 表示候选版本通过结构检查，原本合法的区间也没有被移到其他合法位置。两个完全相同且正常的快照也会通过。
- 返回 1 表示已写出报告，有候选区间无效、覆盖缺口、重复分配，或原本合法的映射被改动。数据集有意保留多余视频帧时需要人工判断。
- 返回 2 表示无法完成对比，例如视频内容变化、非视频的轨迹字段变化、网络中断或输入格式不支持。

`per_episode.csv` 每个轨迹与相机组合一行，保留两版文件索引、帧区间与标记。`changes.csv` 只列出改动或异常记录。`files.csv` 记录逐文件帧数、帧率和覆盖情况。`summary.json` 保留来源、元数据校验值和整组统计。`report.md` 和 `report.html` 便于阅读。

所有帧区间从零计数，包含起点，不含终点。将时间戳乘以帧率后，距整数帧的容差为 0.001 帧。逐文件按区间并集计算覆盖情况，重复次数累计同一帧从第二次起的额外分配。

## 适用范围与来源

面向 LeRobot v3.0 标准路径、单视频轨、恒定采样间隔的普通 MP4。两版须使用同一批视频、相同的 info 和非视频轨迹字段。公开 Hub 读取支持单页文件树，每份元数据上限 256 MiB，单个视频的 moov 上限 32 MiB。大目录可使用本地快照。

工具核对帧数和文件区间，不验证像素内容、呈现顺序、剪辑列表、实际解码结果、动作或传感器同步。请结合训练读取器抽查。仓库只包含派生的数值和合成测试用例。

原始问题由 [lucky07-07](https://github.com/huggingface/lerobot/issues/5039) 提出，[arun-elr](https://github.com/huggingface/lerobot/issues/5039#issuecomment-6564771579) 核对了文件边界，[CyberNativeAI](https://github.com/huggingface/lerobot/issues/5039#issuecomment-6988008346) 提供了修复提案链接。本项目独立实现了可复用的跨版本复核工具。参阅[格式文档](https://huggingface.co/docs/lerobot/lerobot-dataset-v3)与[复现步骤](README.md#reproduce-the-checks)。
