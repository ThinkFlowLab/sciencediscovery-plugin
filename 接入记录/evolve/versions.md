# Evolve 版本记录

## 基线

- 原版 SD：`3847d728a`（`/home/administrator/workspace/agent/dev/sciencediscovery_github`）
- 插件分支：`feat/evolve-parity`，基线 `bc1e375`（版本 `0.9.244`）
- 宿主：WorkSwarm `v0.2.11.beta1`

## 提交与回退

| 序号 | 提交 | 功能点 | 摘要 | 回退方式 |
| --- | --- | --- | --- | --- |
| c1 | `6d90924` | PLG-EVOLVE-ALG-01 | 新增 `evolve_algorithms/`（统一 Algorithm 接口、内置 puct/openevolve 与 `era` 别名、目录自注册），接入 `engines/programs/design/experiment/agent_tools/extension/runtime_server/runtime_env/setup_sd/search_service/evidence/memory`；未知算法明确拒绝 | `git revert 6d90924` |
| c2 | `a1caf1e` | PLG-EVOLVE-MEM-01（核心） | 新增 `evolve_memory.py`；`--memory/--memory-task`、工具/摘要读写钩子、长度上限（2000/500/8）、错误隔离、科学记忆分离、清除与禁用 | `git revert a1caf1e` |
| c3 | `38c98cc` | PLG-EVOLVE-MEM-01（界面/工具） | 面板与模式条任务记忆开关/状态/清除按钮；`create_evolve_run` 增加 `memory/memoryTaskId`；新增 `clear_evolve_memory` 工具 | `git revert 38c98cc` |
| c4 | `120b6fc` | E2E-EVOLVE-04（G3/G7/I19） | `task_step` 序号/`since`/完成缓存；`runtime_client` 重连（3 次×2s）与事件去重；`record_progress` 按 seq 去重 | `git revert 120b6fc` |
| c5 | `bbac60a` | I6 / E2E-EVOLVE-02 | 丢失扩展 `droppedExpansions/droppedReasons` 透出到 job/summary/面板 | `git revert bbac60a` |
| c6 | `85baaf8` | 前端入口对齐（插件侧） | 独立 Evolve 右侧面板与持久任务卡、入口 openPanel 指向 evolve、科研笔记移除 Evolve 二级导航；新增 UI 布局测试 8 项 | `git revert 85baaf8` |
| c7 | `628fdae` | 前端布局对齐（插件侧） | 任务卡移至 `conversation.input.above`；右侧 Evolve 面板增加 SD 风格概览/曲线/搜索树/预算，新增 SVG 图表与树生成及资源缓存 | `git revert 628fdae` |
| c8 | `f527f75` | 检查点入对话流与任务卡显示规则 | 设计/检查点阶段隐藏任务卡；检查点在输入框上方对话区渲染；保留 design.request 锚点；移除 composer 重复检查点；新增/更新测试 | `git revert f527f75` |
| docs | 本提交 | 过程文档 | 阶段 1–7 设计/验收/报告文档（`接入记录/evolve/`） | `git revert <docs commit>` |

## 构建产物（阶段 7 本地）

- `extensions/science-discovery/ScienceDiscovery-0.9.244.zip`
- SHA-256：`5bd7d7315f9ebca8f103248731fa27c6bf8d03ff985d343e62b6b745df28bc9f`
- 大小：3,112,520 字节
- 真机验收最终构建：`ScienceDiscovery-0.9.245.zip`，SHA-256 `b5fe1747e03eab39f3f1f575091e60e3d9f1a3bc2de455551718d0ebebd8548a`，大小 3,113,650 字节（第一次界面调整重建）
- 第二次界面调整最终构建：`ScienceDiscovery-0.9.245.zip`，SHA-256 `e21368069d4ae3aa79f5cfec5a7b23c4d0fc81f33d8332347d67f042cb14316e`，大小 3,117,649 字节
- 检查点入流/任务卡规则调整最终构建：`ScienceDiscovery-0.9.245.zip`，SHA-256 `5dd752d3437da5faa16c587c2210d631622f6e7a3cf8c9f91d593ddee0c9d59c`，大小 3,117,434 字节
- 注意：该 ZIP 被 `.gitignore` 忽略，不入库；真机安装以构建日志与 SHA 为准。

## 文档版本记录

- 阶段 1：`design/build_inventory.py` → `evolve_features.json/md`（173 项，原版测试名全部可回查；A10 无直接单测）
- 阶段 2/3：`design/build_parity.py` → `evolve_parity.json/md`（最终 173 项：一致 41、等价 94、可直接补齐 11、依赖宿主 19、不适用 8）
- 阶段 3：`design/D1_分类定路与开发顺序.md`、`design/D3_依赖WorkSwarm.md`（R1–R5）
- 阶段 4：`design/D2_开发方案.md`
- 阶段 6：`验收日志/baseline-全量.log`、c1–c5 三份日志各一、`最终-全量.log`
- 阶段 7：`reports/真机验收清单.md`、`reports/证据模板/Evolve-验收证据模板.json`、`reports/真机验收脚本/check_evidence.py`、`验收日志/阶段7-*.log`
- 收尾：`reports/交付报告.md`、`problems/问题记录.md`、`lessons.md`
