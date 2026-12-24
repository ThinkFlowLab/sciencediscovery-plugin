# 版本记录（Evolve 算法插件）

- 原版 SD：`3847d728a`；插件基线：`bc1e375`（0.9.244）；宿主：WorkSwarm `v0.2.11.beta1`
- 分支：`feat/evolve-algorithm-parity`（worktree `worktrees/evolve-algorithm`）

| 提交 | 内容 | 退回方式 |
| --- | --- | --- |
| `566d267` | c1 统一算法注册表 `evolve_algorithms/`，串联 engines/programs/runtime_server/setup_sd/runtime_env | `git revert 566d267` |
| `9d01d86` | c2 命令/工具/面板/design 按注册表选择算法，未知算法明确拒绝 | `git revert 9d01d86` |
| `7b31140` | c3 面板展示已注册算法说明与单次调用上限 | `git revert 7b31140` |
| `40fb6d3` | 阶段 1–4 文档与脚本 | `git revert 40fb6d3` |
| `2d03951` | 版本升到 0.9.245，供真机安装识别 | `git revert 2d03951` |

构建：`cd extensions/science-discovery && python3 build.py` → `ScienceDiscovery-0.9.245.zip`，SHA-256 `e0d81f3e4b7525b835b9722b8f75a38807b12fd58818341ce64e7a96d385345e`。
