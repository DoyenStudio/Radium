# radium 1.3.0 公开接口文档

> 适用于网易《我的世界》服务端（`Python 2.7.13`）。**运输模组**（管道、线缆等）通过 `query` 查找端口并通过 `move_*` / `distribute_*` 搬运资源；**机器模组**通过 `register_provider` 声明方块各面可存取的物品、FE 或流体。同一个模组可以同时承担两种角色。

**组件标识**：`serverApi.GetComponent(levelId, "radium", "transfer")` · **API 版本**：`(1, 3, 0)` · **示例**：[机器示例](../examples/third_party_machine.py) · [物品示例](../examples/third_party_items.py) · [游戏验收](VALIDATION.md)

---

## 目录

- [1. 快速接入](#1-快速接入)
  - [1.1 获取服务端组件](#11-获取服务端组件)
  - [1.2 运输模组：查询并搬运 FE](#12-运输模组查询并搬运-fe)
  - [1.3 机器模组：开放电池端口](#13-机器模组开放电池端口)
- [2. 服务发现、版本与生命周期](#2-服务发现版本与生命周期)
- [3. 事务系统](#3-事务系统)
  - [3.1 嵌套事务与基本操作](#31-嵌套事务与基本操作)
  - [3.2 提交顺序与回调契约](#32-提交顺序与回调契约)
  - [3.3 原生提交失败与故障隔离](#33-原生提交失败与故障隔离)
- [4. 能力注册与查询](#4-能力注册与查询)
- [5. 能量能力（FE）](#5-能量能力fe)
- [6. 流体能力（Fluid）](#6-流体能力fluid)
- [7. 物品能力（自 1.2.0 起）](#7-物品能力自-120-起)
- [8. 转移语义与自定义端点协议](#8-转移语义与自定义端点协议)
  - [8.1 通用转移与别名消重](#81-通用转移与别名消重)
  - [8.2 自定义端点基础协议与视图委托](#82-自定义端点基础协议与视图委托)
  - [8.3 可选协议：流体量化提取（自 1.3.0 起）](#83-可选协议流体量化提取自-130-起)
  - [8.4 可选协议：物品身份规范化（自 1.3.0 起）](#84-可选协议物品身份规范化自-130-起)
- [9. 原版容器适配（自 1.3.0 起）](#9-原版容器适配自-130-起)
- [10. 原生 NBT 安全快照与恢复](#10-原生-nbt-安全快照与恢复)
- [11. 游戏内验证与接入检查](#11-游戏内验证与接入检查)
- [附录：公开接口速查表](#附录公开接口速查表)

---

## 1. 快速接入

### 1.1 获取服务端组件

将以下惰性获取函数放在使用方的服务端脚本中：

```python
import mod.server.extraServerApi as serverApi


def get_transfer_api():
    api = serverApi.GetComponent(serverApi.GetLevelId(), "radium", "transfer")
    if api is None or api.API_VERSION[0] != 1:
        return None
    return api
```

> [!IMPORTANT]
> - 仅在需要使用传输联动时调用 `get_transfer_api()`；返回 `None` 时跳过联动、保留模组自身流程，**切勿把早期取得的 `None` 永久缓存**。
> - 使用方无需导入 `radium_scripts`，不要调用 `CreateComponent`，也无需在 `manifest.json` 中声明强制依赖。

### 1.2 运输模组：查询并搬运 FE

```python
def push_up(dimension, source_pos):
    api = get_transfer_api()
    if api is None:
        return 0
    x, y, z = source_pos
    try:
        source = api.query(api.ENERGY, dimension, source_pos, face=1)
        target = api.query(api.ENERGY, dimension, (x, y + 1, z), face=0)
        if source is None or target is None:
            return 0
        with api.open_transaction() as tx:
            moved = api.move_energy(source, target, 200, tx)
            tx.commit()
        return moved
    except api.TransactionError as exc:
        recovery_error = getattr(api, "RecoveryError", None)
        if recovery_error is not None and isinstance(exc, recovery_error):
            # 原值无法确认恢复：交给宿主报告并停止相关库存的调度。
            raise
        # 端口可能已卸载或重绑，交给宿主下一轮重新查询。
        return 0
```

- 两次 `query` 的 `face` 均相对于**各自被查询的方块**（上例中源方块顶面 `1` 对接目标方块底面 `0`）。
- 若目标仅能接收 `60 FE`，提交后源端也只扣除 `60 FE`，函数返回 `60`。
- 搬运流体时两端均查询 `api.FLUID`，并调用如 `api.move_fluid(source, target, "minecraft:water", 250, tx)`，返回量以 **mB** 计。

### 1.3 机器模组：开放电池端口

```python
def register_battery(api, loaded_batteries):
    def provider(dimension, pos, face):
        battery = loaded_batteries.get((dimension, pos))
        if battery is None:
            return None
        if face == 0:
            return battery.input_port
        if face == 1:
            return battery.output_port
        return None

    api.register_provider(api.ENERGY, "example:battery", provider)
    return provider
```

**典型接入步骤：**

1. **注册一次 provider**：取得兼容组件后，为实际方块 ID 注册 provider 并保存返回的回调引用；`loaded_batteries` 由宿主维护，键为 `(维度整数, (x, y, z))`。
2. **创建共享存储与方向视图**：机器加载时创建或恢复 `battery.energy`，再用 `api.energy_view(battery.energy, can_extract=False)` 创建 `input_port`、用 `api.energy_view(battery.energy, can_insert=False)` 创建 `output_port`，然后加入字典。上下两面共享同一份储量。
3. **卸载与停用**：单台机器卸载时，从字典移除该实例并调用 `api.invalidate()` 使已有查询代理失效（同类其他机器继续复用已注册的 provider）。停用整类方块的联动时，传入保存的回调调用 `api.unregister_provider(api.ENERGY, "example:battery", provider)`。

> [!TIP]
> 需要包含存档回调、稀疏流体槽、FE 与流体原子配方以及安全卸载的完整范例，请参阅 [third_party_machine.py](../examples/third_party_machine.py) 与 [third_party_items.py](../examples/third_party_items.py)。

---

## 2. 服务发现、版本与生命周期

所有调用都必须在 `radium` 服务端组件所属的**服务端主线程**执行。

### 组件常量与异常属性

| 属性 | 当前值 / 类型 | 说明 |
| :--- | :--- | :--- |
| `api.API_VERSION` | `(1, 3, 0)` | 语义化版本三元组 `(major, minor, patch)` |
| `api.ENERGY` | `"radium:energy"` | 能量（FE）能力标识 |
| `api.FLUID` | `"radium:fluid"` | 流体（mB）能力标识 |
| `api.ITEM` | `"radium:item"` | 物品能力标识 |
| `api.TransactionError` | 异常类（继承 `RuntimeError`） | 事务冲突、过期代理、非法报价或可恢复原生提交失败 |
| `api.RecoveryError` | 异常类（继承 `TransactionError`） | 原生写入失败且无法确认完整补偿，携带 `fault_id` 并触发故障隔离 |

### 版本特性兼容矩阵

| 最低版本要求 | 新增能力 |
| :--- | :--- |
| `(1, 0, 0)` | 基础 FE / 流体存储、事务系统、能力注册与查询、原生 NBT 快照 |
| `(1, 1, 0)` | 不可变流体身份与属性（`fluid_resource`、`get_fluid_id`、`get_fluid_properties`）、流体快照 Schema 2 |
| `(1, 2, 0)` | 完整物品能力（`api.ITEM`、物品身份、原生物品字典互转、堆叠上限、优先合堆、物品快照） |
| `(1, 3, 0)` | 原版容器适配、炼药锅功能开关、流体量化提取协议、物品身份规范化协议、`RecoveryError` 故障隔离 |

### 服务端 Tick 与退出维护

`radium` 在每个模拟 tick **仅执行两项维护任务**，不进行任何自动资源调度：

1. 中止跨 tick 未关闭的遗留事务；
2. 重试此前失败的脏持久化（`persist`）回调。

退出世界时执行最后一次维护并清理全部 provider 引用。

---

## 3. 事务系统

### 3.1 嵌套事务与基本操作

通过 `api.open_transaction(parent=None)` 开启事务。务必使用 `with` 语句块，并在确认所有条件满足后显式调用 `tx.commit()`；未调用 `commit()` 离开 `with` 块将自动中止并回滚本层修改。

```python
with api.open_transaction() as root:
    with api.open_transaction(root) as attempt:
        if api.move_energy(source, target, 100, attempt) == 100:
            attempt.commit()
    # 这里还可继续操作流体或物品；全部完成后统一提交。
    root.commit()
```

| 接口 | 说明 |
| :--- | :--- |
| `api.open_transaction(parent=None)` | 立即创建并成为当前活动事务。已有活动事务时**必须**显式传入当前事务作为 `parent`，禁止隐式加入。 |
| `api.create_cell(state, read=None, apply=None, persist=None, changed=None, owner=None, valid=None)` | 为现有缓存创建事务 `Cell`；`state` 只能是不可变标量或元组。 |
| `tx.read(cell)` | 读取本层暂存值（若本层未修改则向上追溯至已提交值）。 |
| `tx.write(cell, immutable_value)` | 在本层暂存不可变新状态。 |
| `tx.guard(predicate)` | 立即校验并在提交时再次核验端点或前提条件。 |
| `tx.abort()` | 立即关闭并放弃本层事务。 |
| `tx.commit()` | 子事务提交仅将修改合并至父事务；根事务提交才落地真实状态与回调。 |
| `cell.set(value)` | 非事务场景的立即写入口（仅用于兼容既有调用）：**仅在无活动事务时可用**，触发持久化但不合成业务通知。 |

> [!WARNING]
> - 事务**不得**跨 tick、跨线程或跨服务实例使用。
> - 子事务放弃会保留父层状态；父层放弃会一并丢弃所有已合并的子层。
> - 若同一 `Cell` 的外部缓存、版本或有效性在根提交前被修改，提交时将抛出 `TransactionError`。
> - **禁止**在事务内调用任何绕过事务直接修改底层缓存的方法，也不要直接改写 `cells` 或 `state`。

### 3.2 提交顺序与回调契约

仅最外层的**根事务**提交会执行真实写入、持久化与通知：

```mermaid
flowchart TD
    S1["1. 预校验与准备：核验 guard、Cell 版本、外部原值与生命周期，准备原生前像与目标像"]
    S2["2. 应用与核验：写入可恢复内存 -> 逐个原生写入并回读 -> 复核最终事务状态"]
    S3["3. 版本与脏合并：递增 Cell 版本，按 owner 合并脏持久化并关闭事务"]
    S4["4. 持久化与通知：先执行 persist，再按队列排出合并后的 changed 与统计回调"]

    S1 --> S2 --> S3 --> S4
```

| 回调 | 签名与行为契约 |
| :--- | :--- |
| `read()` & `apply(value)` | **必须成对提供**。`read()` 返回不可变快照；`apply(value)` **仅更新可恢复内存**，必须支持恢复原值，严禁执行 NBT 写入、触发事件、发包或开启事务。 |
| `persist()` | 写入当前最终快照，只做持久化，不得修改资源或开启事务。失败时必须抛出异常（原生 API 返回 `False` 时由适配方主动抛异常），库记录日志并在下个 tick 重试。 |
| `changed(changes)` | 接收 `[(cell, original, final), ...]`，调用时所有参与资源均已提交。可在其中标记 UI 待同步，也可开启新事务；通知通过队列顺序排出，不会递归重入。 |
| `on_insert(actual)` / `on_extract(actual)` | 能量统计回调，按 handler `owner` 与进/出方向合并，在最终提交后触发。 |
| `owner` 合并原则 | 同一逻辑所有者的所有 `Cell` 应共享同一个可哈希 `owner`、同一 `persist` 和同一 `changed` 回调，从而跨 FE / 流体 / 物品合并为一次存档与一次通知。 |

> [!NOTE]
> - 本库仅保证**单线程内存事务**，不承诺多方块 NBT 写盘的崩溃原子性。
> - 通知回调抛出异常会被记录日志，但**不会回滚已提交资源，也不会重放转移**。
> - 持久化失败后脏状态保留在 `api.manager.dirty` 中（可用于调试观察）。机器卸载前应调用 `api.flush()` 并确认真实保存成功。

### 3.3 原生提交失败与故障隔离

内置 `vanilla` 适配层通过内部 `prepare / write / restore` 参与者衔接网易原生容器 API，**不会**将原生写入塞进 `Cell.apply` 或可重试的 `persist`。

- **提交失败补偿**：逆序补偿所有已尝试写入的原生参与者（包括失败的那一个），随后恢复并核验内存。普通容器通过容器 API 逐槽写入与补偿（双箱共享同一访问基准）；三类炉与酿造台保留 NBT 后端，不会将普通双箱补偿切走整份 NBT 回写。
- **已确认完整恢复**：抛出普通 `TransactionError`，宿主可在下一轮重新 `query` 后尝试新事务。
- **无法确认恢复（故障隔离）**：抛出 `RecoveryError`（继承 `TransactionError`，携带 `fault_id`），记录诊断并**永久隔离**该根事务涉及的全部 `Cell`、`owner` 与原生参与者。

> [!CAUTION]
> **遇到 `RecoveryError` 后的处理准则：**
> - 被隔离库存的所有面均不可继续访问；重新获取查询代理、等待下个 tick 或触发 `invalidate()` 都**不会**自动解封。
> - 宿主必须优先捕获 `RecoveryError`（参见 [1.2 节示例](#12-运输模组查询并搬运-fe)），立即停止相关库存的调度，禁止将其视作普通容量不足或自动重试。
> - 必须依据诊断日志人工核对并修复现场后再重载服务；**单纯重载服务不等于已修复资源差额**。
> - 原生提交期间禁止通过 `radium` 重入读写；库仅延迟自身的失效处理，不拦截其他模组事件；已提交转移**永不重放**。

---

## 4. 能力注册与查询

```python
api.register_provider(api.ENERGY, "example:machine", provider)
handler = api.query(api.ENERGY, dimension, (x, y, z), face)
api.unregister_provider(api.ENERGY, "example:machine", provider)
```

### 注册表接口

| 方法 | 返回值 | 说明 |
| :--- | :--- | :--- |
| `register_provider(capability, block_id, provider)` | `None` | 必须在事务外调用。为注册方块自动启用原生 `BlockRemove` 监听。重复注册同一回调有效且不改变修订号；换用不同回调抛出 `ValueError`。 |
| `unregister_provider(capability, block_id, provider)` | `bool` | 必须在事务外调用。传入注册时的原回调；匹配移除后返回 `True` 并触发失效，未匹配返回 `False`。 |
| `get_provider_revision(capability)` | `int` | 仅在指定能力的 provider 集合发生实际增删时递增，可用于检测已有线缆/管道需补查的情况。 |
| `query(capability, dimension, pos, face=None)` | 保护代理或 `None` | `dimension` 为整数，`pos` 为三整数坐标。按 `CheckChunkState` -> `GetBlockNew` -> `provider` 顺序查找；未加载、无匹配或返回 `None` 时返回 `None`。 |
| `invalidate()` | `None` | 使当前所有已发出的查询代理失效（延迟至非原生提交窗口生效）。 |

### `provider(dimension, pos_tuple, face)` 契约

- 仅查询宿主的已加载机器池，返回属于当前组件的 handler 或 `None`。
- 区块加载、机器构造、宿主存档读写与资源修改**均必须在 provider 之外完成**。
- 内置 `vanilla` provider 可读取已加载原版容器的类型、配对与内容以构造适配视图，但绝不生成战利品、不创建机器、不写入资源。

### 绝对面编号约定

`face` 始终代表**被查询目标方块自身的原生绝对面**；相邻方块查询时必须由调用方自行换算为目标面：

| `face` 值 | 对应绝对面 | 常见对应关系（源面 -> 目标面） |
| :---: | :--- | :--- |
| `0` | 下（Down / `-Y`） | 源 `1`（上） -> 上方目标 `0`（下） |
| `1` | 上（Up / `+Y`） | 源 `0`（下） -> 下方目标 `1`（上） |
| `2` | 北（North / `-Z`） | 源 `3`（南） -> 南侧目标 `2`（北） |
| `3` | 南（South / `+Z`） | 源 `2`（北） -> 北侧目标 `3`（南） |
| `4` | 西（West / `-X`） | 源 `5`（东） -> 东侧目标 `4`（西） |
| `5` | 东（East / `+X`） | 源 `4`（西） -> 西侧目标 `5`（东） |
| `None` | 无面访问 | 权限由 provider 自行决定，**不会**自动绕过过滤规则 |

### 代理保护与失效规则

- 查询注册表不缓存宿主机器对象；`vanilla` 适配层会复用同一物理库存的 `owner` 与槽位身份。
- `query` 返回的保护代理在每次操作与提交时均会重新核验原生方块名、区块加载状态与失效代数；代理过期后抛出 `TransactionError`，调用方在下一轮调度重新 `query` 即可。
- 方块放置/移除、邻居变化与区块加载/卸载会保守地使所有旧查询代理失效。
- **以下场景需宿主主动调用 `api.invalidate()`**：自定义多方块控制器重绑、机器面模式或过滤器变更、单台机器从对象池卸载。同时，provider 和 `Cell` 的 `valid` 回调也应检查机器是否仍是对象池中的当前实例。**请勿长期缓存查询代理。**

---

## 5. 能量能力（FE）

> [!IMPORTANT]
> **统一单位约定**：能量全程统一使用 **FE**。所有端点的储量、容量、存取量、转移返回量、每次调用限额以及 `on_insert` / `on_extract` 回调数量均以 FE 计；自定义端点也必须遵守此约定。库不提供其他能量单位或换算分支。

### 数值与限额规则

- 数量必须为**非负整数**（兼容值为整数的有限 `float`），拒绝 `bool`、小数、负数、`NaN` 与无穷；运行时允许 Python `long`，但不得直接持久化。
- `can_insert` / `can_extract` 可为布尔值或无参函数；`max_insert` / `max_extract` 可为非负整数、无参函数或 `None`。
- `max_insert` / `max_extract` 是**单次 handler 调用的限额**，而非每 tick 或每事务的全局预算。
- 方向权限、容量及限额在事务**提交时**都会重新核验；`on_insert(actual)` / `on_extract(actual)` 仅在根事务最终提交后调用。

### 创建与组合方法

| 方法 | 说明 |
| :--- | :--- |
| `create_energy_storage(capacity, amount=0, saved=None, persist=None, changed=None, owner=None)` | 创建单 Cell FE 存储；`saved` 非 `None` 时从快照恢复。 |
| `create_energy_handler(cells, capacity, can_insert=True, can_extract=True, max_insert=None, max_extract=None, valid=None, on_insert=None, on_extract=None, owner=None)` | 基于同一组件下非空、无重复的 FE Cell 序列构造端点；`capacity(cell)` 返回该 Cell 容量。 |
| `combine_energy(handlers, valid=None)` | 按给定顺序串联调用多个能量端点。 |
| `create_voiding_energy(on_insert=None, valid=None)` | 虚空接收端：接受任意有限非负 FE，无储量、不可提取，提交后通过 `on_insert` 统计。 |
| `energy_view(handler, can_insert=True, can_extract=True, valid=None, max_insert=None, max_extract=None)` | 委托原端点并附加方向与单次调用限额限制（多层视图只能收紧权限，不会放宽原端点限额）。 |

### 能量端点公开方法

| 方法 | 说明 |
| :--- | :--- |
| `get_amount(tx=None)` | 返回当前 FE 储量；显式传入 `tx` 可读取本层暂存值，省略时读取已提交状态。 |
| `get_capacity()` | 返回总容量（FE）。 |
| `insert(amount, tx)` | 尝试注入 `amount` FE，返回实际接收量。 |
| `extract(amount, tx)` | 尝试提取 `amount` FE，返回实际提取量。 |

### 能量转移方法

```python
moved = api.move_energy(source, target, amount, tx)
total = api.distribute_energy(source, targets, amount, tx)
```

均返回实际转移的 FE 整数值；转移语义与别名消重见 [8.1 节](#81-通用转移与别名消重)。

---

## 6. 流体能力（Fluid）

### 6.1 流体身份与属性（自 1.1.0 起）

```python
coolant = api.fluid_resource("example:coolant", {
    "grade": 2,
    "components": {"example:additive": 0.125},
})
view = api.fluid_view(
    tank,
    accepts=lambda slot, resource: api.get_fluid_id(resource) == "example:coolant",
)
with api.open_transaction() as tx:
    received = view.insert(coolant, 250, tx)
    tx.commit()
```

| 方法 | 说明 |
| :--- | :--- |
| `fluid_resource(fluid_id, properties=None)` | 创建不可变流体身份；无属性时仍直接返回字符串 ID。 |
| `get_fluid_id(resource)` | 获取基础流体 ID（`namespace:name`）。 |
| `get_fluid_properties(resource)` | 返回脱离身份对象的属性深拷贝副本。 |

**身份与属性规范：**
- 流体身份由基础 `namespace:name` 与完整属性组成；属性字典键顺序不影响相等性与哈希值。
- 同 ID 但属性不同的流体**不能混合，也不能互相提取**；纯字符串 ID 仅匹配无属性流体。按基础类型过滤时请使用 `get_fluid_id`，精确匹配时直接比较完整身份。
- 属性根节点必须为 `dict`，值支持嵌套 `dict` / `list`、字符串、整数（含运行时 `long`）、有限 `float`、`bool` 与 `None`。键必须为字符串，`unicode` 自动规范化为 UTF-8 `str`；`int`、`float`、`bool` 保留各自类型区分。
- 创建身份时执行深度冻结，`.properties` 与 `get_fluid_properties` 均返回深拷贝，外部修改不会污染已有身份。身份对象本身是不可变、可哈希的元组对象，可直接安全存入 `Cell`，无需导入库内部类。

### 6.2 存储、视图与端点方法

| 工厂 / 视图方法 | 说明 |
| :--- | :--- |
| `create_fluid_storage(capacities, saved=None, persist=None, changed=None, owner=None)` | `capacities` 为非空的 `{非负整数槽位: 容量mB}` 字典（允许稀疏不连续），初始为空；`saved` 非 `None` 时恢复快照。 |
| `create_fluid_handler(cells, capacity, input_slots=None, output_slots=None, accepts=None, valid=None)` | `cells` 将非负整数槽位映射到同一组件下互不相同的 Cell，每个 Cell 保存 `(resource, amount)`；`capacity(slot)` 返回槽容量。 |
| `fluid_view(handler, slots=None, input_slots=None, output_slots=None, valid=None, accepts=None)` | 委托原端点，附加可见槽位、方向与资源过滤（`accepts(slot, resource)` 在提交时重验）。 |

**流体端点公开方法**（参数 `fluid_id` 均接受字符串 ID 或 `fluid_resource` 身份；传 `tx` 可读取暂存状态）：

| 方法 | 返回值与契约 |
| :--- | :--- |
| `get_slots()` | 返回可见槽位序号元组；调用方应遍历返回值以兼容稀疏槽位。 |
| `get_resource(slot, tx=None)` | 该槽的完整流体身份，空槽返回 `None`。 |
| `get_amount(slot, tx=None)` | 该槽储量（mB），空槽返回 `0.0`。 |
| `get_capacity(slot, fluid_id=None)` | 该槽总容量（mB）；传入身份且被输入规则拒绝时返回 `0.0`。 |
| `is_valid(slot, fluid_id)` | 输入方向及过滤规则是否允许该身份（不代表槽内一定有剩余空间）。 |
| `insert(fluid_id, amount, tx, slot=None)` | 返回本次实际接收的 mB 数；指定 `slot` 时仅尝试该槽，否则按配置顺序跨槽操作。 |
| `extract(fluid_id, amount, tx, slot=None)` | 返回本次实际提取的 mB 数；指定 `slot` 时仅尝试该槽。 |

**选项与特殊流体规则：**
- `input_slots` / `output_slots` 必须为无重复的已有槽位：`None` 表示全部槽，`()` 表示禁用该方向。
- 数量为非负有限浮点 mB，空槽严格表示为 `(None, 0.0)`，单槽不混液。
- **创造模式无限源**：仅当槽容量明确设为 `float("inf")` 时生效——首次正量插入会配置其完整流体身份，此后拒绝继续插入，提取不减少储量。这是显式的非守恒设施。
- **有限槽双精度守恒**：有限槽使用双精度浮点 mB（不强制量化为整数）。库会检查实际储量差能否被精确表示，并仅报告实际可表示的差值：舍入时可能少接收，无法表示正变化时返回 `0`（例如 `2**54 mB` 的有限罐无法提取 `1 mB`，绝不会凭空向目标提供）。跨槽/跨目标累加无法精确表示时跳过对应操作；最终源端提取总量与目标接收总量必须严格相等，否则抛出 `TransactionError` 并放弃该转移子事务。

### 6.3 流体转移方法

```python
moved = api.move_fluid(source, target, fluid_id, amount, tx)
total = api.distribute_fluid(source, targets, fluid_id, amount, tx)
```

均返回实际转移的 mB 数量；支持量化源端协商（见 [8.3 节](#83-可选协议流体量化提取自-130-起)）。

---

## 7. 物品能力（自 1.2.0 起）

物品能力复用与 FE / 流体一致的服务发现、provider、Cell 与事务机制。接入前请检查 `api.API_VERSION >= (1, 2, 0)`。

### 7.1 物品身份与原生物品字典

```python
gear = api.item_resource_from_stack({
    "newItemName": "example:gear",
    "newAuxValue": 0,
    "count": 8,
    "userData": {"grade": 2},
})
stack = api.item_stack(gear, 3)  # 新字典；原始数量 8 不属于 gear 身份
```

| 方法 | 说明 |
| :--- | :--- |
| `item_resource(item_id, aux=0, properties=None)` | 创建不含数量的不可变、可哈希物品身份。 |
| `get_item_id(resource)` / `get_item_aux(resource)` | 读取基础物品 ID / `aux`。 |
| `get_item_properties(resource)` | 返回附加数据的脱离副本。 |
| `item_resource_from_stack(stack)` | 从网易原生物品字典提取身份（忽略 `count`）；`None`、空字典或 `count == 0` 返回 `None`。 |
| `item_stack(resource, count=1)` | 构造新的原生物品字典（输出新字段名 `newItemName` / `newAuxValue`）；`count == 0` 时返回 `None`。 |

**物品身份与字典转换规则：**
- 所有物品接口均接受身份对象，或表示 `aux=0` 且无附加数据的 `namespace:name` 字符串。`None` 仅表示空槽，不是合法操作身份；`minecraft:air` 会被拒绝。
- 数量、`aux`、槽位与容量必须为**非负整数**，拒绝 `bool`、任何浮点数（包括 `1.0`）与无穷；运行时允许 `long`。
- 身份由 ID、`aux` 与全部附加字段共同决定，数量独立。同 ID 不同 `aux`、耐久、附魔或 `userData` 的物品不会混堆。
- 属性支持原生 `dict` / `list` / `tuple`、字符串、整数、有限 `float`、`bool` 与 `None`（键为字符串）；结构与标量类型均参与相等比较，**`list` 与 `tuple` 有区别**。创建时深度冻结。
- 属性中禁止包含保留键：`count`、`newItemName`、`itemName`、`newAuxValue`、`auxValue`。
- `item_resource_from_stack` 接受 `newItemName` / `newAuxValue`，兼容旧 `itemName` / `auxValue`（同时出现时必须一致）；非空字典必须含 `count`。其余字段全部保留（含 `userData`、`enchantData`、`modEnchantData`、`durability`、`extraId`），附魔列表中的 `tuple` 保持原类型。空值与缺失字段不会自动合并，需要规范化时应在创建身份前统一处理。

### 7.2 槽位、堆叠上限与视图

| 方法 | 说明 |
| :--- | :--- |
| `create_item_storage(capacities, stack_limit, saved=None, persist=None, changed=None, owner=None, input_slots=None, output_slots=None, accepts=None, valid=None)` | 创建稀疏槽位库存；`capacities` 为非空的 `{槽号: 槽位容量}` 字典。 |
| `create_item_handler(cells, capacity, stack_limit, input_slots=None, output_slots=None, accepts=None, valid=None)` | 基于现有 Cell 构造端点；`capacity(slot)` 返回槽位容量。 |
| `item_view(handler, slots=None, input_slots=None, output_slots=None, valid=None, accepts=None)` | 委托端点并收紧可见槽、输入/输出槽及物品过滤。 |
| `save_item(handler)` | 创建完全脱离缓存的 NBT 安全库存快照。 |

> [!IMPORTANT]
> **`stack_limit` 契约**：`stack_limit` 为必传参数，可为非负整数或 `stack_limit(resource)` 回调。每个物品在槽位中的实际容量为 `min(槽位容量, stack_limit(resource))`。核心不调用 Minecraft 也不猜测默认堆叠上限（如普通物品 64、投掷物 16、工具 1），由宿主依据物品定义提供；该上限不属于物品身份，恢复快照时需由宿主重新提供。

- Cell 状态为 `(resource, count)`，空槽严格为 `(None, 0)`；多面与控制器别名必须共享同一真实槽位的 Cell。
- `input_slots` / `output_slots` 中 `None` 表示全部槽，`()` 表示禁用该方向；`accepts(slot, resource)` 仅过滤输入，**已存物品即使不再允许输入仍可按输出规则提取**。
- 动态缩容不会删除已有物品，仅阻止继续插入；恢复超容量快照会报错，需由宿主显式迁移。

**物品端点公开方法：**

| 方法 | 契约 |
| :--- | :--- |
| `get_slots()` | 返回可见槽位序号元组，不可假设连续。 |
| `get_resource(slot, tx=None)` | 返回当前物品身份；空槽返回 `None`。 |
| `get_amount(slot, tx=None)` | 返回当前整数数量；传 `tx` 可读暂存状态。 |
| `get_capacity(slot, resource=None)` | 返回槽位总容量；指定 `resource` 时计入堆叠上限，输入被禁用或过滤时返回 `0`。 |
| `is_valid(slot, resource)` | 是否允许该物品输入（不代表有剩余空间）。 |
| `insert(resource, amount, tx, slot=None)` | 返回实际插入数量；省略 `slot` 按配置输入槽顺序处理。 |
| `extract(resource, amount, tx, slot=None)` | 返回实际提取数量；仅匹配完整身份。 |
| `storage_capacity(slot, resource=None)` | *仅内置 handler 提供*：不含自动化方向/过滤的物理容量，供恢复校验使用；自定义端点无需实现。 |

### 7.3 物品转移、优先合堆与跨资源配方

```python
moved = api.move_item(source, target, resource, amount, tx)
total = api.distribute_item(source, targets, resource, amount, tx)
inserted = api.insert_item_stacking(target, resource, amount, tx)
```

- `move_item` / `distribute_item` 返回实际移动的整数数量，遵循标准子事务模拟与别名消重。
- 普通无槽位 `insert` 按端点自身槽序处理；`insert_item_stacking` 是显式的**单槽优先合堆辅助函数**：先补齐已有同身份堆叠，再使用空槽（要求目标端点支持单槽操作）。它只执行插入、不替调用方扣除来源，且随父事务放弃而撤销、不自行提交根事务。

**物品 + 流体原子配方示例：**

```python
# 示例仅接受铁锭，上限明确为 64（不代表所有物品均堆叠 64）。
inventory = api.create_item_storage(
    {0: 64, 4: 64},
    stack_limit=64,
    accepts=lambda slot, resource: api.get_item_id(resource) == "minecraft:iron_ingot",
)
water = api.create_fluid_storage({0: 1000})

with api.open_transaction() as tx:
    if (inventory.extract("minecraft:iron_ingot", 2, tx, slot=0) == 2 and
            water.extract("minecraft:water", 100, tx) == 100):
        tx.commit()
```

> [!TIP]
> 使用 `create_cell(read=..., apply=..., persist=..., changed=...)` 绑定既有物品缓存时，`apply` 必须仅更新可回滚内存，`persist`/`changed` 在根提交后执行，切勿在暂存阶段调用直接写接口。完整示例见 [third_party_items.py](../examples/third_party_items.py)。

---

## 8. 转移语义与自定义端点协议

### 8.1 通用转移与别名消重

所有 `move_*` 与 `distribute_*` 均遵循同一套可回滚子事务协议：

1. 在会被放弃的子事务中模拟源端提取，确认可用供给；
2. 按调用方给定的 `targets` 顺序依次暂存接收（调用方应将高优先级目标放在前面，并提前过滤掉 `query` 返回的 `None`）；
3. 最终仅从源端精确扣除各目标实际接收的总量（若源端无法兑现相同数量，整次调用回滚）；
4. 在外层根事务提交前，不产生任何外部副作用。

- 源端单次限额对该轮分配整体有效，被目标拒收的余量保留在源端。
- **别名消重（`storage_ids`）**：凡与源端或本轮已考虑目标的 `storage_ids` 相交的端点都会被保守跳过；`combine_energy` 同样会跳过与前面端点重叠的整个后续端点。重叠的多 Cell 组合可能少传，但绝不会重复扣取。
- **请勿**通过重复创建 `Cell` 包装同一真实存储来伪装独立端点——控制器与多个 IO 方块必须共享同一组 `Cell`。同一槽位不能经由两个面重复参与；同罐/同库存内不同槽位互转，应分别使用只含各自槽位的 `fluid_view` / `item_view`（例如 `item_view(inventory, slots=(0,))`）。
- 本轮优先级、全网总预算与调度时机完全由调用方掌控，不应将 `insert`/`extract` 单次限额当作全局公平策略。

### 8.2 自定义端点基础协议与视图委托

自定义端点需满足以下公开协议（无需暴露内部 `cells`、容量回调或方向字段）：

- 提供属于当前组件的 `manager` 属性、稳定的 `storage_ids` 身份集合，以及对应能力（能量 / 流体 / 物品）的全部公开方法；每个真实存储必须使用同一身份标记，不得为别名重新生成。
- 所有读写均须遵守传入事务，支持放弃与嵌套模拟；生命周期与业务约束由端点自行 guard，不得在模拟中执行立即写入或发送通知。
- **按槽身份（推荐）**：流体与物品端点可额外实现 `get_storage_ids(slots=None)`，返回所选槽位对应的稳定身份集合（内置存储、查询代理与视图均支持），从而允许同容器不同槽位互转。未实现时，子视图会保守保留原端点的完整 `storage_ids`，同源分槽互转将被消重跳过。

**视图委托行为：**
- `energy_view` / `fluid_view` / `item_view` 可包装原始存储、查询代理、组合能源、其他视图及遵守公开协议的自定义端点，直接调用原端点方法，保留虚空接收、自定义规则、失效检查与提交后回调。
- 多层视图**只能收紧权限**：外层声明输入槽不能恢复内层已禁用的方向；能源附加限额随原端点更新且不会放宽底层限额；视图的 `valid()` 仅附加额外生命周期约束。
- 流体/物品视图在**未限制槽位且未新增输入过滤**时，无槽位调用原样委托给原端点，保留其整体批量调度逻辑；一旦限制槽位或增加 `accepts`，则会按视图顺序逐槽调用原端点的单槽方法（仅支持整体处理的自定义端点必须明确拒绝不支持的单槽操作）。生命周期、实际容量、堆叠上限及参与权限在提交时重验。

### 8.3 可选协议：流体量化提取（自 1.3.0 起）

流体端点可实现 `extraction_candidates(resource, amount, tx, slots=None)`，用于支持按固定台阶存取的容器（如炼药锅）：

- 仅读取当前事务状态，不修改资源、不发送通知、不写世界；`slots=None` 表示全部允许输出的槽，空序列表示无可用槽。
- 返回值约定：
  - `None`：不启用量化协商，沿用常规“模拟源端 -> 分配目标 -> 精确扣源”流程；
  - `()`：当前请求与槽位限制下无任何可提取数量；
  - 有限 `tuple`：严格递减、无重复的正数候选序列，每项有限且 `<= amount`，且必须能在当前事务状态下被精确提取。
- `move_fluid` / `distribute_fluid` 在可放弃子事务中探测候选，按从大到小依次尝试目标顺序与别名消重。当目标实际接收总量恰好也是合法候选时，精确扣源并保留本轮；否则放弃整轮（含暂存状态与通知）并尝试下一候选；无共同数量时返回 `0`。非法候选或无法兑现的报价仍抛 `TransactionError`。
- 查询代理原样转发该方法；`fluid_view` 将指定槽与自身输出槽取交集，绝不扩大底层权限。候选不是跨 tick 预算，也不形成资源预留。

### 8.4 可选协议：物品身份规范化（自 1.3.0 起）

物品端点可实现 `normalize_resource(resource)`，用于抹平引擎边界的派生字段或默认表示差异：

- 仅执行与端点实际存储一致的**无损身份规范化**，返回符合物品身份协议的值；不接收 `tx`，不修改资源、不通知、不写世界。
- 返回值应可直接与该端点的 `get_resource` 结果比较，并与 `insert` / `extract` 的解释保持一致。
- `insert_item_stacking` 在匹配非空槽前，会先在可放弃的探测子事务中调用该方法一次，再用规范化结果进行已有堆叠匹配与后续插入。属性存在但不可调用时抛 `TransactionError`，非法返回值将被拒绝。
- 查询代理与 `item_view` 校验生命周期后转发 `normalize_resource`（底层未实现时返回核心规范化后的原身份），转发不会扩大槽位或输入权限。`move_item` / `distribute_item` 不会全局改写所有端点的身份，也不影响核心 `ItemResource` 的精确相等与快照契约。

---

## 9. 原版容器适配（自 1.3.0 起）

服务端组件启动时自动注册受支持的原版物品容器（通过 `query(api.ITEM, ...)` 查询）。炼药锅内置流体 provider **默认关闭**，需操作员通过指令显式开启：

- 启用：`/radium function enable cauldron_interact`（启用后可通过 `query(api.FLUID, ...)` 查询）
- 关闭：`/radium function disable cauldron_interact`（关闭后旧句柄失效，需重新查询）

开关按世界保存；运输模组可通过 `get_provider_revision(api.FLUID)` 感知状态变化。若第三方模组已为任意一种炼药锅注册了流体 provider，启用指令会报告冲突并保留第三方注册。独立内存测试实例 `TransferService` 不会自动连接游戏或注册原版容器。

### 9.1 支持容器与面规则一览

`face` 为目标方块绝对面；`face=None` 表示合法面的权限并集，但**不能**绕过物品过滤。读取接口可查看可见槽位，输入与输出权限按下表严格限制：

| 原版容器 | 能力 / 槽位范围 | 输入权限 | 输出权限 |
| :--- | :--- | :--- | :--- |
| **普通箱、陷阱箱、铜箱**（含全部 8 种氧化/涂蜡变体） | `ITEM` · 单箱 `0～26`，双箱 `0～53` | 所有面，全部槽 | 所有面，全部槽 |
| **木桶** | `ITEM` · `0～26` | 所有面，全部槽 | 所有面，全部槽 |
| **潜影盒**（未染色、全色及旧 aux） | `ITEM` · `0～26` | 所有面，全部槽（**拒绝任何原版潜影盒**） | 所有面，全部槽 |
| **漏斗** | `ITEM` · `0～4` | 所有面，全部槽 | 所有面，全部槽 |
| **发射器、投掷器** | `ITEM` · `0～8` | 所有面，全部槽 | 所有面，全部槽 |
| **熔炉、烟熏炉、高炉**（含燃烧变体） | `ITEM` · 原料 `0`、燃料 `1`、产物 `2` | 顶面（`1`）-> 槽 `0`；四侧（`2～5`）-> 槽 `1`（仅合法燃料，拒绝空桶） | 底面（`0`）-> 槽 `2` 以及槽 `1` 的空桶 |
| **酿造台** | `ITEM` · 原料 `0`、瓶类 `1/2/3`、燃料 `4` | 顶面（`1`）-> 合法原料进槽 `0`；四侧（`2～5`）-> 瓶类进 `1/2/3`（各最多 1 件）、烈焰粉进 `4` | 底面（`0`）-> 仅 `1/2/3`（不等待酿造完成，**不抽取**槽 `0` 残留玻璃瓶） |
| **炼药锅**（需开启 `cauldron_interact`） | `FLUID` · 槽 `0`（`1000 mB`） | 所有面，普通水或熔岩 | 所有面，普通水或熔岩 |

> [!NOTE]
> - 面规则以网易《我的世界》中原版漏斗实测行为为准：炉顶允许放入泥土等非配方物品；炉侧接受橡木木板和煤块，拒绝绯红木板与空桶；酿造台侧面接受空玻璃瓶，底面不抽取槽 `0` 残留瓶。
> - 炉燃料优先依据原生 `fuelDuration`，并补充明确的原生方块燃料，不按第三方物品名称后缀猜测；酿造原料采用原版配方名单。
> - 适配仅开放库存读写，不接管原版熔炼、酿造、漏斗节拍、红石、铜傀儡或玩家交互；容量与上限由原生数据核验，读取失败绝不视作空槽。

### 9.2 双箱身份与生命周期

- 双箱两半以 `(维度, 排序后的两半坐标)` 组成同一物理库存身份，共享同一个 `owner` 与槽位 `Cell`。
- 无论从哪一半、哪一面查询，底层均以**字典序较小的半箱**为原生访问基准，公开槽号 `0..53` 固定对应这一基准（调用方切勿自行对另一半加 `27`）。
- 转移函数自动识别两半属于同一库存，避免重复计算容量或将同一槽当作两个独立来源。
- 配对关系、两半区块状态、方块类型与容量在操作及提交时实时核验；合箱、拆箱、半箱替换/卸载，或铜箱氧化/涂蜡引起身份变化后，旧端口失效并须重新查询。库不会为访问另一半强制加载区块。

### 9.3 炼药锅水位与量化规则

| 原版水位 | `0` | `1` | `2` | `3` | `4` | `5` | `6` |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **对应水量（mB）** | `0` | `167` | `333` | `500` | `667` | `833` | `1000` |

- **普通水**：每次存取自动选择不超过请求量的最大完整水位差并返回实际差值。例如：空锅请求注入 `200 mB` -> 实际接收 `167 mB`；含 `333 mB` 时请求抽取 `200 mB` -> 实际抽出 `166 mB`（剩余 `167 mB`）。
- **熔岩**：仅支持空锅与满锅之间的整桶（`1000 mB`）存取。请求 `999 mB` 返回 `0`，请求 `1001 mB` 最多移动 `1000 mB`。来源储量、目标空间与宿主单次预算均须 `>= 1000 mB`；库**不跨调用累计小额预算**（每次上限 `500 mB` 的管道无法直接搬运熔岩）。
- 水与熔岩仅可在空锅时切换；带附加属性的流体不被视为普通水或熔岩。
- 炼药锅通过量化候选协议（[8.3 节](#83-可选协议流体量化提取自-130-起)）参与 `move_fluid` / `distribute_fluid`：找不到共同支持的完整档位差时返回 `0`，既不留下部分注入，也不会将容量不足当作事务异常。宿主应严格按返回的实际数量扣除预算，不可假设每档均为 `167 mB`。

### 9.4 拒绝开放的容器与原生边界物品规范化

- **拒绝开放**：末影箱（依赖玩家上下文）、未展开战利品的容器（不会因读取主动生成战利品，待原版初始化后再查询），以及装有药水、染色水、细雪、异常部分熔岩、未知内容或不可确认原生数据格式的炼药锅。
- **原生边界物品 NBT 规范化**（仅作用于 `vanilla` 端口，不影响核心 `item_resource` 与普通模组库存）：
  - 附魔、耐久、`extraId`、自定义提示等便利字段映射至对应原生 NBT；保留 `userData`、方块放置/破坏限制等可往返数据。
  - `itemId`、`isDiggerItem`、`modId`、`modItemId`、`showInHand` 等 API 派生字段不参与原生物品身份。
  - 存在重复表示冲突、未知字段或无法无损往返的数据时直接拒绝，绝不静默截断。
  - 从原版槽位搬运物品时，优先使用该端口 `get_resource(slot, tx)` 返回的已规范化身份；`vanilla` 端口同时实现了 `normalize_resource(resource)` 供 `insert_item_stacking` 匹配已有堆叠。

---

## 10. 原生 NBT 安全快照与恢复

`save_energy(handler)`、`save_fluid(handler)` 与 `save_item(handler)` 均生成完全脱离运行缓存、仅含原生安全类型（无 Python `long`、无 `inf`/`NaN`、无 `tuple`、无异构 `list`）的字典。

**推荐组合存档写法**（同一 `owner` 的多种资源合并为一个字典，通过单次 `bdata[key] = value` 整体赋值）：

```python
bdata["example:resources"] = {
    "energy": api.save_energy(energy),
    "fluid": api.save_fluid(tank),
    "items": api.save_item(inventory),
}
```

> [!WARNING]
> 持久化时必须通过 `bdata["key"] = value` 整体赋值，**不要只就地修改嵌套字典**。仅写入缓存后立即读回无法证明 NBT 已真实落盘——务必通过“保存 -> 退出世界 -> 重进检验原生数据”验证。

### 快照 Schema 规范

| 资源类型 | 当前 Schema | 结构示例与编码细节 |
| :--- | :---: | :--- |
| **能量（FE）** | `schema: 1` | `{"schema": 1, "limbs": [低位, ..., 高位]}`<br/>以 `10^9` 为基数拆分为 `int32` 数组，`0` 编码为 `[0]`；避免写 `long`、整份 JSON 序列化或大整数转 `float` 丢精度。 |
| **流体（Fluid）** | `schema: 2` | `{"schema": 2, "slots": {"0": {"resource": 身份记录或None, "amount": "0x1.0p+0", "infinite": bool}}}`<br/>槽位键统一字符串；`amount` 使用 `float.hex()` 规范字符串逐比特保留 `binary64`（绕过原生 `float32` 截断）；无限源写零的 `hex` 并置 `infinite: True`。无属性身份写字符串，有属性身份写 `{"id": 基础ID, "properties": 属性树}`。 |
| **物品（Item）** | `schema: 1` | `{"schema": 1, "slots": {"0": {"resource": 身份记录或None, "amount": "3"}}}`<br/>身份记录为 `{"id": ID, "aux": "0", "properties": 属性树}`；数量与 `aux` 编码为十进制字符串。属性树在流体递归编码基础上增加 `tuple` 标签，其元素亦编码为同质 `dict` 列表。 |

**递归属性树编码（流体 Schema 2 / 物品 Schema 1 共用）：**
每个节点统一编码为 `{"type": 类型名, "value": 数据}`——整数用十进制字符串，`float` 用 `hex` 字符串，`bool` 用 `"0"`/`"1"`，`None` 用空字符串 `""`，`dict` 的值与 `list`/`tuple` 的元素均递归为同质属性记录 `dict`。

### 恢复、兼容与迁移契约

- 在初始化阶段通过 `create_*_storage(..., saved=data)` 恢复，**不触发**修改通知。
- **严格校验**：恢复时精确核对 schema、键集合、槽位集合、数量、身份与物理容量；损坏、未知槽位、非法无限状态或超容量数据直接报错，**绝不静默丢弃资源**。
- 物品恢复校验的是物理容量，不因当前输入过滤或只出方向拒绝已有库存；`save_item` 同样不受当前输入方向或动态缩容影响。
- **流体 Schema 1 兼容**：仍兼容读取 Schema 1 的字符串身份与浮点数量；若旧数量超出配置容量，仅当其恰好等于该容量转 `float32` 后的值时按容量恢复，其他超量仍报错。下次保存自动升级为 Schema 2——**1.0 版本无法读取 Schema 2，升级后切勿直接降级库版本**。
- 槽位增删、容量缩小或历史旧存档迁移均由宿主自行处理（可传入自定义 `persist` 回调），本库不替宿主迁移旧数据。

---

## 11. 游戏内验证与接入检查

在游戏服务端、且**无活动事务**时运行内置隔离自测（不接触任何真实世界机器）：

```python
result = api.run_self_tests()
# 返回字典：{"ok": bool, "passed": [...], "failed": {...}, "total": int}
assert result["ok"]
```

**第三方模组接入验收清单：**
- [ ] 未安装 `radium` 时模组可正常启动并运行自身逻辑；
- [ ] 已安装 `radium` 时，机器与管道可按绝对面正确互通；
- [ ] 区块卸载、合箱/拆箱、面配置变更后能捕获 `TransactionError` 并在下一轮重新 `query`；
- [ ] 捕获 `RecoveryError` 后能停止调度相关库存而不自动重放；
- [ ] 执行“保存 -> 退出世界 -> 重新进入”后，FE / 流体 / 物品储量与 NBT 属性完整一致。

详细验证记录与测试脚本说明见 [游戏验收文档](VALIDATION.md)。

---

## 附录：公开接口速查表

| 分类 | 成员 | 引入版本 |
| :--- | :--- | :---: |
| **常量与异常** | `API_VERSION`、`ENERGY`、`FLUID`、`ITEM`、`TransactionError` | `1.0.0`（`ITEM` 自 `1.2.0`） |
| **故障异常** | `RecoveryError` | `1.3.0` |
| **事务与维护** | `open_transaction`、`create_cell`、`flush`、`tick`、`invalidate`、`run_self_tests` | `1.0.0` |
| **能力注册表** | `register_provider`、`unregister_provider`、`query`、`get_provider_revision` | `1.0.0`（`get_provider_revision` 建议 `hasattr` 检测） |
| **能量（FE）** | `create_energy_storage`、`create_energy_handler`、`combine_energy`、`create_voiding_energy`、`energy_view`、`move_energy`、`distribute_energy`、`save_energy` | `1.0.0` |
| **流体（Fluid）** | `create_fluid_storage`、`create_fluid_handler`、`fluid_view`、`move_fluid`、`distribute_fluid`、`save_fluid` | `1.0.0` |
| **流体身份** | `fluid_resource`、`get_fluid_id`、`get_fluid_properties` | `1.1.0` |
| **物品（Item）** | `item_resource`、`get_item_id`、`get_item_aux`、`get_item_properties`、`item_resource_from_stack`、`item_stack`、`create_item_storage`、`create_item_handler`、`item_view`、`move_item`、`distribute_item`、`insert_item_stacking`、`save_item` | `1.2.0` |
| **端点可选协议** | `get_storage_ids(slots=None)`（1.1+）、`extraction_candidates(...)`（1.3+）、`normalize_resource(...)`（1.3+） | `1.1.0` / `1.3.0` |
