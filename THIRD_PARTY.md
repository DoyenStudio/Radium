# 第三方来源与许可说明

## ToolDelta

`behavior_pack/radium_scripts/tooldelta` 取自 ToolDeltaMod 的 `lite` 分支，基准提交为 [a0320212beefa4c3ba0a861d9a22eb22d45d7811](https://github.com/SuperScript-PRC/ToolDeltaMod/tree/a0320212beefa4c3ba0a861d9a22eb22d45d7811)。

随包仅保留 `srv.py` 中的 `CF` 与 `LEVEL_ID`、服务端事件包装与监听，以及自定义方块移除事件的登记逻辑；服务端系统与组件的生命周期由 `radium` 自行管理。

**适配调整**：上游 `BlockRemoveServerEvent.AddExtraBlocks` 原先将方块 ID 加入物品使用白名单；本项目已改为调用 `ListenOnBlockRemoveEvent`，使引擎为已登记方块派发移除事件。

该上游提交未附独立的许可证文件，随附的版权与许可声明见 [LICENSE.workspace-source](LICENSE.workspace-source)。

## 设计参考

本项目在能力 provider、资源 handler 与事务模型设计上参考了 NeoForge 26.3.x（提交 `3bb720446f9290c23eaf493a467a3eaaa93efe1b`，版权归 NeoForged and contributors，SPDX 许可证标识 `LGPL-2.1-only`）。本库面向网易《我的世界》Python 2.7 环境独立实现，未复制或翻译任何 NeoForge Java 源码，也不提供 Java 二进制或 API 兼容性。

1.2.0 引入的物品能力进一步参考了同版本 NeoForge 中 `transfer/item/ItemResource.java`、`ItemStacksResourceHandler.java`、`transfer/ResourceHandler.java`、`StacksResourceHandler.java` 与 `ResourceHandlerUtil.java` 的设计理念，包括物品身份与数量分离、按身份计算容量、事务内槽位存取及显式优先合堆。原生物品字典字段与附魔 `tuple` 格式参考了 [ToolDelta 物品定义](https://github.com/SuperScript-PRC/ToolDeltaMod/blob/ee005eb319b74fb9a6b649a9af38ad830cbb7c73/define/item.py)。
