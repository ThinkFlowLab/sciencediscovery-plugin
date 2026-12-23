# SD 原版完整操作界面 - 原版功能盘点（阶段 1）

- 原版 SD：`3847d728a`；共 19 项；分组：A 6、B 5、C 6、D 2

| 编号 | 分组 | 功能点 | 原版出处 | 原版测试用例 |
| --- | --- | --- | --- | --- |
| A1 | A | 桌面应用主壳（App 根组件、会话与侧栏组织） | `apps/desktop/src/App.tsx`（`export function App(`） | — |
| A2 | A | 侧栏会话与项目列表 | `apps/desktop/src/views/Sidebar.tsx`（`export function Sidebar(`） | — |
| A3 | A | 输入框、队列、附件托盘 | `apps/desktop/src/views/Composer.tsx`（`export function Composer(`） | — |
| A4 | A | 工作区文件树构建与搜索 | `apps/desktop/src/app/file-tree.ts`（`export function buildFileTree`） | `apps/desktop/tests/` |
| A5 | A | 多标签预览状态 | `apps/desktop/src/app/preview-tabs.ts`（`export interface TabState`） | — |
| A6 | A | 左右面板可拖拽分栏与宽度 | `apps/desktop/src/app/panel-split.ts`（`export const LIST_DEFAULT_WIDTH`） | — |
| B1 | B | 文档预览类型分发（Markdown/JSON/CSV/代码/HTML/图片/PDF） | `apps/desktop/src/views/DocumentPreview.tsx`（`export function DocumentPreview(`） | — |
| B2 | B | XLSX 工作簿多 Sheet 渲染与切换 | `apps/desktop/src/views/DocumentPreview.tsx`（`function WorkbookView`） | — |
| B3 | B | PDB/CIF 等分子结构三维渲染 | `apps/desktop/src/views/StructureViewer.tsx`（`export default function StructureViewer`） | — |
| B4 | B | 阅读字号持久化与全屏/放大控件 | `apps/desktop/src/views/ReaderFontControls.tsx`（`export function ReaderFontControls`） | — |
| B5 | B | Markdown 渲染与引用芯片 | `apps/desktop/src/Markdown.tsx`（`export const Markdown = memo`） | — |
| C1 | C | 完整系统设置对话框（模型/搜索/记忆等分组） | `apps/desktop/src/views/SystemSettingsDialog.tsx`（`export type SettingsGroup`） | — |
| C2 | C | 轨迹时间线与事件筛选视图 | `apps/desktop/src/views/Trajectory.tsx`（`function atBottom`） | — |
| C3 | C | 科学记忆卡片与溯源对话框 | `apps/desktop/src/views/MemoryCardDialog.tsx`（`export type ErrorRecovery`） | — |
| C4 | C | 成果对话框与导出 | `apps/desktop/src/views/ArtifactDialog.tsx`（`export function ArtifactDialog`） | — |
| C5 | C | 研究包导出导入对话框 | `apps/desktop/src/views/ResearchPackage.tsx`（`export interface PackageRequest`） | — |
| C6 | C | 全屏图标控件 | `apps/desktop/src/views/FullscreenIcon.tsx`（`export function FullscreenIcon`） | — |
| D1 | D | 阅读字号常量与默认值 | `apps/desktop/src/app/reader-font.ts`（`export const READER_FONT_SIZES`） | — |
| D2 | D | 预览快照缓存 | `apps/desktop/src/app/document-cache.ts`（`export `） | — |
