#!/usr/bin/env python3
import json
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PLUGIN=Path("/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/legacy-ui/extensions/science-discovery")
DATA={
"A1":("等价","package/plugins/research/extension.py","插件复用 WorkSwarm 会话壳和消息流，研究入口在输入框下方与右侧面板；不复制 Electron 独立窗口", ""),
"A2":("等价","package/plugins/research/extension.py","会话/项目侧栏由宿主提供，插件不重复实现", ""),
"A3":("等价","package/plugins/research/extension.py","输入框、队列、附件与权限卡由宿主 native composer 提供；插件只在 input.below 放模式条", ""),
"A4":("不适用","package/plugins/research/extension.py","插件环境没有 SD 桌面文件树部件，宿主未开放文件树槽位；预览从「预览」页/工作区文件入口进入", "R2"),
"A5":("不适用","package/plugins/research/extension.py","插件不使用 SD 多标签预览状态，右侧阅读器一次展示一个预览或研究包面板", "R2"),
"A6":("不适用","package/plugins/research/extension.py","面板宽度/分栏由宿主 shell 控制，插件无对应状态", ""),
"B1":("一致","reader/index.tsx","插件阅读器从原版 apps/desktop/src 构建，包含相同 DocumentPreview 类型分发", ""),
"B2":("一致","reader/index.tsx","插件阅读器包含原版 WorkbookView，支持 XLSX 多 Sheet 切换", ""),
"B3":("一致","reader/StructureViewer.tsx","插件结构阅读器/ Mol* 复用原版三维渲染与交互，原有 check_reader/check_molstar 覆盖", ""),
"B4":("依赖宿主","reader/StructureViewer.tsx","宿主拒绝 fullscreen API，结构查看改为阅读器内放大；Markdown 字号控件未接入插件阅读器，缺少可持久化的宿主阅读器设置接口", "R1"),
"B5":("一致","reader/Report.tsx","插件阅读器复用原版 Markdown 渲染和引用芯片", ""),
"C1":("等价","package/plugins/research/extension.py","完整设置页由宿主设置界面承接，插件只注册自己的面板/卡片", ""),
"C2":("依赖宿主","package/plugins/research/extension.py","宿主有轨迹 UI，但默认 trajectory_ui.enabled=false 且系统插件无 trajectory ops，插件事件不能进入宿主时间线", "R3"),
"C3":("等价","package/plugins/research/extension.py","宿主 memory Portal 与插件右侧图谱面板承接；不另做 SD 桌面 MemoryCardDialog", ""),
"C4":("等价","package/plugins/research/extension.py","成果/版本/导出由插件右侧面板与宿主预览承接，不复制完整 SD 桌面对话框布局", ""),
"C5":("等价","package/plugins/research/artifacts.py","研究包导出/只读查看在插件阅读器与面板提供；可写导入/跨会话副本受宿主会话接口限制", ""),
"C6":("依赖宿主","reader/StructureViewer.tsx","宿主拒绝 fullscreen API，改用阅读器内「放大查看/退出放大」与 Esc 返回", "R1"),
"D1":("依赖宿主","reader/StructureViewer.tsx","reader 构建禁用 localStorage，Markdown 字号持久化未接入；宿主无阅读器字号设置接口", "R1"),
"D2":("等价","reader/index.tsx","阅读器一次打开一个文件，切换文件即刷新状态；无需桌面多标签文档缓存", ""),
}
def main():
    inv=json.loads((ROOT/"legacy_ui_features.json").read_text(encoding="utf-8"))
    items=inv["items"]; ids={i["id"] for i in items}; assert ids==set(DATA)
    counts=Counter(v[0] for v in DATA.values())
    out=[]
    for it in items:
        j,loc,note,need=DATA[it["id"]]
        if loc:
            p=PLUGIN/loc; assert p.is_file(), loc
        out.append({**it,"judgment":j,"plugin_location":loc,"note":note,"host_need":need})
    (ROOT/"legacy_ui_parity.json").write_text(json.dumps({"upstream_commit":inv["upstream"]["commit"],"plugin_baseline":"bc1e375 (0.9.244)","counts":dict(counts),"items":out},ensure_ascii=False,indent=2),encoding="utf-8")
    md=["# SD 原版完整操作界面 - 能力对照表（阶段 2）","",f"- 原版 SD `{inv['upstream']['commit']}`；插件基线 `bc1e375`（0.9.244）；共 {len(out)} 项","- 判断："+"、".join(f"{k} {v}" for k,v in sorted(counts.items())),"","| 编号 | 功能点 | 判断 | 插件现状（源码位置） | 说明 | 宿主接口需求 |","| --- | --- | --- | --- | --- | --- |"]
    for x in out:
        md.append(f"| {x['id']} | {x['description']} | {x['judgment']} | {('`'+x['plugin_location']+'`') if x['plugin_location'] else '—'} | {x['note']} | {x['host_need'] or '—'} |")
    (ROOT/"legacy_ui_parity.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    print("ok",dict(counts))
if __name__=="__main__": main()
