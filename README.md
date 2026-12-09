# Radium

> 网易《我的世界》服务端（Python 2.7.13）的可选资源传输前置库，为第三方模组提供统一的 **物品（Item）**、**流体（Fluid）** 与 **能量（FE）** 事务接口。

**版本**：`1.3.0` · **运行环境**：网易服务端 `Python 2.7.13` · **支持能力**：物品 / 流体 / FE · **集成方式**：可选前置，零脚本导入

[快速获取](#安装与可选获取) · [完整接口文档](docs/API.md) · [游戏指令](#游戏指令) · [原版容器](#原版容器vanilla) · [代码示例](#文档与示例导航) · [构建与验证](#构建与验证)

---

## 工作方式

各模组通过同一套公开服务端组件接入：**机器模组**向 `radium` 注册资源端口，**管道/线缆模组**按坐标与面查询端口并发起事务搬运；同一个模组可同时承担两种角色。

```mermaid
flowchart LR
    Machine["机器模组（注册资源端口）"] -- "register_provider" --> Radium["radium 服务端组件"]
    Vanilla["原版容器适配（箱子 / 炉 / 酿造台 / 炼药锅）"] -- "内置 provider" --> Radium
    Pipe["管道 / 线缆模组（查询与搬运）"] -- "query / move_* / distribute_*" --> Radium
```

---

## 核心能力一览

| 模块 | 提供的能力 |
| :--- | :--- |
| **物品（Item）** | 不可变物品身份（ID + aux + 完整附加数据，数量独立），支持原生物品字典往返与附魔 `tuple`；稀疏槽位、宿主堆叠上限、方向/物品过滤、共享视图、按序转移与显式优先合堆（`insert_item_stacking`）。 |
| **能量（FE）** | 统一以 **FE** 计量的非负整数存储（储量、容量、传输量、每次调用限额与回调数量均以 FE 计）；支持组合存储、只入/只出视图、虚空接收端和每次调用限额。 |
| **流体（Fluid）** | 流体 ID + 可选不可变属性身份、双精度浮点 mB 存储、稀疏槽位、输入/输出槽过滤、资源过滤、共享视图与显式无限源（`float("inf")`）；有限流体按实际可表示的储量差报告数量，精度不足时少接收或返回 `0`，并严格核对源端与目标总量。 |
| **统一事务** | 物品、FE 与流体共用同一套内存事务：嵌套子事务提交仅合并到父事务，最外层根事务提交时才统一更新内存、执行持久化并派发通知；委托视图保留原端点限制与自定义规则。 |
| **搬运与发现** | `move_item`、`move_energy`、`move_fluid` 及按调用方顺序分配的 `distribute_*`，基于共享 Cell 身份自动消重，避免同一控制器的别名端口重复参与；按能力、方块 ID、维度、坐标与目标绝对面查询，仅查已加载区块、不创建机器。 |
| **原版容器** | 默认注册普通箱、陷阱箱、八种铜箱、木桶、潜影盒、漏斗、发射器、投掷器、三类炉（含燃烧变体）与酿造台（双箱两半共享库存身份）；启用 `cauldron_interact` 后支持炼药锅 1000 mB 流体端口。 |
| **安全持久化** | 原生 NBT 安全快照：FE 大整数编码为 `int32` 数组，流体快照（Schema 2）用 `hex` 字符串保留完整浮点数量与属性，物品快照无 `tuple`/`long`/`inf` 或异构列表；永不写入 `long` 或 `inf`。 |
| **隔离自测** | 仅在游戏解释器内运行的独立内存自测（`api.run_self_tests()`），不访问或修改真实世界机器。 |

> [!NOTE]
> **职责边界**：`radium` 不维护电线或管道拓扑，不自行搬运资源，也不规定 tick 频率、全网预算或公平策略——调度优先级、速率与网络行为完全由调用方决定。原版适配不接管原版加工、漏斗节拍或红石逻辑。

---

## 安装与可选获取

将本项目的 `behavior_pack` 与 `resource_pack` 导入开发环境。`radium` 启动时会自动注册并在 `levelId` 上创建唯一服务端组件，第三方模组按需获取即可：

```python
import mod.server.extraServerApi as serverApi

api = serverApi.GetComponent(serverApi.GetLevelId(), "radium", "transfer")
if api is None:
    # 前置未安装或尚未初始化：使用方继续执行自身原有流程。
    pass
elif api.API_VERSION[0] == 1:
    # 兼容 radium v1，启用联动功能。
    pass
```

> [!IMPORTANT]
> - 使用方**无需**导入 `radium_scripts`，**不要**调用 `CreateComponent`，也**无需**在 `manifest.json` 中声明强制依赖。
> - 请在所有附加包脚本加载结束后获取，或在首次业务调用时惰性获取；**不要把早期取得的 `None` 永久缓存**。
> - 仅服务端提供资源传输组件，客户端没有资源写入组件。

---

## 最小事务示例

```python
energy = api.create_energy_storage(10000, amount=1000)
tank = api.create_fluid_storage({0: 4000, 3: 4000})

with api.open_transaction() as tx:
    if (energy.extract(80, tx) == 80 and
            tank.insert("minecraft:water", 250.0, tx, slot=0) == 250.0):
        tx.commit()
# 任一步数量不足时，离开 with 块会自动放弃本次扣费与注水，不产生任何副作用。
```

> [!TIP]
> 精确配方必须检查每一步返回的**实际数量**，确认全部满足后再调用 `tx.commit()`。所有转移方法均返回**实际移动量**，而非剩余未接收量（overflow）。

---

## 游戏指令

操作员与命令方块可使用以下指令，功能开关按世界持久保存：

| 指令 | 说明 |
| :--- | :--- |
| `/radium version` | 显示当前服务端组件的 API 版本号 |
| `/radium feature enable cauldron_interact` | 为普通炼药锅和熔岩炼药锅启用内置流体端口 |
| `/radium feature disable cauldron_interact` | 关闭内置炼药锅流体端口，已有端口句柄立即失效 |

> [!NOTE]
> `cauldron_interact` 默认处于**关闭**状态，需要在目标世界中显式执行启用指令。

---

## 原版容器（vanilla）

安装 `radium` 后即可直接通过 `query(api.ITEM, dimension, pos, face)` 查询受支持的原版物品容器；启用 `cauldron_interact` 后可通过 `query(api.FLUID, dimension, pos, face)` 查询炼药锅。内置 provider 同样遵守注册冲突规则。

- **普通/加工物品容器**：支持单/双箱（普通、陷阱、八种铜箱）、木桶、潜影盒、漏斗、发射器、投掷器、三类炉与酿造台，面规则与原版漏斗实测一致。
- **炼药锅量化规则**：总容量 `1000 mB`。水按原版 0～6 级水位映射为 `0 / 167 / 333 / 500 / 667 / 833 / 1000 mB`，每次返回完整水位差；熔岩仅支持空锅与满锅之间的整桶（`1000 mB`）存取，来源、目标空间与传输预算均须 ≥ `1000 mB`，不足一档或一桶返回 `0` 且不跨调用累计预算。
- **不支持的容器**：末影箱、尚未展开战利品的容器，以及装有药水、染色水、细雪等不支持内容的炼药锅不开放端口。

> [!WARNING]
> **原生事务与故障隔离边界**：原生容器读写采用提交前复核、同步写入回读与失败逆序补偿，并非引擎级跨容器原子事务。失败且确认完整补偿后会抛出普通 `TransactionError`，可重新查询再试；若无法确认恢复，会抛出 `RecoveryError` 并隔离涉及的全部库存——此时必须停止调度相关库存，依据诊断人工核对修复后再重载，**禁止自动重放**。详见 [原版容器适配](docs/API.md#9-原版容器适配)。

---

## 文档与示例导航

| 文档 / 示例 | 内容说明 |
| :--- | :--- |
| [第三方模组公开接口文档](docs/API.md) | 完整的组件接口、事务契约、FE/流体/物品 API、自定义端点协议、原版容器规则与 NBT 快照规范 |
| [物品能力接口说明](docs/API.md#7-物品能力) | 物品不可变身份、原生物品字典互转、宿主堆叠上限、优先合堆与物品快照 |
| [原版容器适配契约](docs/API.md#9-原版容器适配) | 各类原版容器面规则、双箱身份、炼药锅水位表与原生边界物品 NBT 规范化 |
| [独立机器完整示例](examples/third_party_machine.py) | 演示服务发现、稀疏流体槽、FE + 流体原子配方、合并存档回调与安全卸载 |
| [物品宿主完整示例](examples/third_party_items.py) | 演示物品库存初始化、宿主堆叠上限、物品 + 流体原子加工与按面 provider 注册 |
| [游戏验收记录](docs/VALIDATION.md) | 游戏 Python 2.7.13 环境下的隔离自测、原版容器实测、保存重进验证与待验收项目 |
| [第三方来源与许可说明](THIRD_PARTY.md) | 内置 ToolDelta 精简副本的来源、许可声明与设计参考说明 |

---

## 构建与验证

### 打包附加包

在项目根目录运行以下命令生成 `addon.zip`：

```powershell
powershell -ExecutionPolicy Bypass -File .\pack.ps1
```

打包脚本仅压缩 `behavior_pack` 与 `resource_pack` 文件，不执行或编译任何项目 Python 文件；生成的 `addon.zip` 已被 `.gitignore` 排除。

### 验证状态与第三方声明

- 隔离自测、原生容器读写及保存重进检查均在网易游戏服务端 Python 2.7.13 环境中执行，完整结果与待验收范围见 [游戏验收记录](docs/VALIDATION.md)。
- `radium` 内置一份来自 ToolDeltaMod `lite` 分支的精简服务端副本，相关来源与许可说明见 [THIRD_PARTY.md](THIRD_PARTY.md)。
