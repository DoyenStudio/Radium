# 第三方来源与许可说明

## ToolDelta

`behavior_pack/radium_scripts/tooldelta` 取自 [ToolDeltaMod](https://github.com/SuperScript-PRC/ToolDeltaMod/tree/a0320212beefa4c3ba0a861d9a22eb22d45d7811) 的 `lite` 分支（基准提交 `a0320212beefa4c3ba0a861d9a22eb22d45d7811`），随包仅保留服务端所需的精简副本，并针对本项目做了少量适配调整。

该上游提交未附独立的许可证文件，随附的版权与许可声明见 [LICENSE.workspace-source](LICENSE.workspace-source)。

## 设计参考

- **NeoForge 26.3.x**（提交 `3bb720446f9290c23eaf493a467a3eaaa93efe1b`，版权归 NeoForged and contributors，SPDX：`LGPL-2.1-only`）：本项目在资源传输与事务模型设计上参考了该版本；本库为网易《我的世界》独立实现，未复制或翻译任何 NeoForge 源码。
- **ToolDeltaMod 物品定义**（[define/item.py](https://github.com/SuperScript-PRC/ToolDeltaMod/blob/ee005eb319b74fb9a6b649a9af38ad830cbb7c73/define/item.py)）：作为网易原生物品字典字段格式的参考。
