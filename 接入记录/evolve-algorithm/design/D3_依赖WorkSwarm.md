# 依赖 WorkSwarm 登记（Evolve 算法插件）

- 原版 SD：`3847d728a`；插件基线：`bc1e375`；宿主：WorkSwarm `v0.2.11.beta1`

## 要等 WS 的接口需求

无。本特性全部在插件自有引擎/适配/面板内实现，不要求宿主新增接口。

## 可以不等 WS 的绕行

| 类别 | 内容 |
| --- | --- |
| 面板渲染 | 只用宿主已允许的 `Dropdown`/`Card`/`Box`/`Text` 组件与现有 `conversation.panel.right` 槽位；未新增组件/图标/槽位，无需宿主改造 |
| 引擎状态自检 | 通过插件自带 `sdresearch` MCP 的 `engine_status` 逐个算法检查，不依赖宿主发现插件算法 |
| 插件状态 | 算法名保存在既有 `design`/`algorithm` 字段，不新增 `recovery.FIELDS` 字段 |

## 每一项卡在哪里

无卡点。所有项均可由插件单方面完成并已在单元测试覆盖。
