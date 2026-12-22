#!/usr/bin/env python3
"""Original SD full desktop-operations UI inventory (stage 1)."""
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SD = Path("/home/administrator/workspace/agent/dev/sciencediscovery_github")
ITEMS = [
("A1","A","桌面应用主壳（App 根组件、会话与侧栏组织）","apps/desktop/src/App.tsx","export function App(", "apps/desktop/tests/boot-screens.test.tsx::"),
("A2","A","侧栏会话与项目列表","apps/desktop/src/views/Sidebar.tsx","export function Sidebar(", "apps/desktop/tests/sidebar.test.tsx::"),
("A3","A","输入框、队列、附件托盘","apps/desktop/src/views/Composer.tsx","export function Composer(", "apps/desktop/tests/composer.test.tsx::"),
("A4","A","工作区文件树构建与搜索","apps/desktop/src/app/file-tree.ts","export function buildFileTree", "apps/desktop/tests/"),
("A5","A","多标签预览状态","apps/desktop/src/app/preview-tabs.ts","export interface TabState", "apps/desktop/tests/document-cache.test.ts::"),
("A6","A","左右面板可拖拽分栏与宽度","apps/desktop/src/app/panel-split.ts","export const LIST_DEFAULT_WIDTH", "apps/desktop/tests/sidebar-width.test.ts::"),
("B1","B","文档预览类型分发（Markdown/JSON/CSV/代码/HTML/图片/PDF）","apps/desktop/src/views/DocumentPreview.tsx","export function DocumentPreview(", "apps/desktop/tests/document-preview.test.tsx::"),
("B2","B","XLSX 工作簿多 Sheet 渲染与切换","apps/desktop/src/views/DocumentPreview.tsx","function WorkbookView", "apps/desktop/tests/xlsx.test.ts::"),
("B3","B","PDB/CIF 等分子结构三维渲染","apps/desktop/src/views/StructureViewer.tsx","export default function StructureViewer", "apps/desktop/tests/document-preview.test.tsx::"),
("B4","B","阅读字号持久化与全屏/放大控件","apps/desktop/src/views/ReaderFontControls.tsx","export function ReaderFontControls", "apps/desktop/tests/reader-font.test.ts::"),
("B5","B","Markdown 渲染与引用芯片","apps/desktop/src/Markdown.tsx","export const Markdown = memo", "apps/desktop/tests/document-preview.test.tsx::"),
("C1","C","完整系统设置对话框（模型/搜索/记忆等分组）","apps/desktop/src/views/SystemSettingsDialog.tsx","export type SettingsGroup", "apps/desktop/tests/about-settings.test.tsx::"),
("C2","C","轨迹时间线与事件筛选视图","apps/desktop/src/views/Trajectory.tsx","function atBottom", "apps/desktop/tests/trajectory-view.test.tsx::"),
("C3","C","科学记忆卡片与溯源对话框","apps/desktop/src/views/MemoryCardDialog.tsx","export type ErrorRecovery", "apps/desktop/tests/api-memory.test.ts::"),
("C4","C","成果对话框与导出","apps/desktop/src/views/ArtifactDialog.tsx","export function ArtifactDialog", "apps/desktop/tests/artifact-directory.test.tsx::"),
("C5","C","研究包导出导入对话框","apps/desktop/src/views/ResearchPackage.tsx","export interface PackageRequest", "apps/desktop/tests/document-cache.test.ts::"),
("C6","C","全屏图标控件","apps/desktop/src/views/FullscreenIcon.tsx","export function FullscreenIcon", "apps/desktop/tests/document-preview.test.tsx::"),
("D1","D","阅读字号常量与默认值","apps/desktop/src/app/reader-font.ts","export const READER_FONT_SIZES", "apps/desktop/tests/reader-font.test.ts::"),
("D2","D","预览快照缓存","apps/desktop/src/app/document-cache.ts","export ", "apps/desktop/tests/document-cache.test.ts::"),
]

def main():
    ids=[x[0] for x in ITEMS]
    assert len(ids)==len(set(ids))
    groups=defaultdict(list)
    for x in ITEMS: groups[x[1]].append(x[0])
    for g,v in groups.items(): assert v==[f"{g}{i}" for i in range(1,len(v)+1)]
    descs=[x[2] for x in ITEMS]; assert len(descs)==len(set(descs))
    for i,g,d,rel,anchor,test in ITEMS:
        p=SD/rel
        assert p.is_file(), rel
        assert anchor in p.read_text(encoding="utf-8",errors="ignore"), (rel,anchor)
        if test and "::" in test and not test.endswith("::"):
            tf, tn = test.split("::",1)
            tp=SD/tf; assert tp.is_file(), tf
            if tn: assert tn in tp.read_text(encoding="utf-8",errors="ignore"), test
    payload={"upstream":{"repo":"openJiuwen-ai/sciencediscovery","commit":"3847d728a"},"feature":"SD 原版完整操作界面","total":len(ITEMS),"items":[{"id":i,"group":g,"description":d,"source":f"{rel}:{anchor}","upstream_test":t} for i,g,d,rel,anchor,t in ITEMS]}
    (ROOT/"legacy_ui_features.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# SD 原版完整操作界面 - 原版功能盘点（阶段 1）","",f"- 原版 SD：`3847d728a`；共 {len(ITEMS)} 项；分组："+"、".join(f"{g} {len(v)}" for g,v in sorted(groups.items())),"","| 编号 | 分组 | 功能点 | 原版出处 | 原版测试用例 |","| --- | --- | --- | --- | --- |"]
    for i,g,d,rel,anchor,test in ITEMS:
        lines.append(f"| {i} | {g} | {d} | `{rel}`（`{anchor}`） | {('`'+test+'`') if test and not test.endswith('::') else '—'} |")
    (ROOT/"legacy_ui_features.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("ok",len(ITEMS),dict(Counter(x[1] for x in ITEMS)))
if __name__=="__main__": main()
