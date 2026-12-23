#!/usr/bin/env python3
"""Build a self-contained acceptance report HTML from report_data.json with embedded screenshots."""
import base64, html, json, mimetypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = json.loads((HERE / "report_data.json").read_text(encoding="utf-8"))
ALLOWED = {"通过", "已开发，真机未验证", "已开发，有缺陷", "已开发，界面入口未做", "等宿主开放接口"}

for cp in DATA["checkpoints"]:
    assert cp["result"] in ALLOWED, cp
    assert cp.get("evidence"), cp
stats = {k: sum(1 for c in DATA["checkpoints"] if c["result"] == k) for k in ALLOWED}
assert sum(stats.values()) == len(DATA["checkpoints"])
non_pass = len(DATA["checkpoints"]) - stats["通过"]
assert non_pass == len(DATA.get("not_passed", [])), (non_pass, len(DATA.get("not_passed", [])))

def esc(v): return html.escape(str(v))

def img_tag(rel):
    p = (HERE / rel).resolve()
    mime = mimetypes.guess_type(str(p))[0] or "image/png"
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return f'<img src="data:{mime};base64,{data}" alt="{esc(rel)}" style="max-width:100%;border:1px solid #ccd6e0;border-radius:6px" />'

shots = []
for s in DATA.get("screenshots", []):
    p = (HERE / s["file"]).resolve()
    assert p.is_file(), p
    shots.append(f'<div style="margin:1rem 0"><h4>{esc(s.get("no",""))} {esc(s.get("title",""))}</h4>{img_tag(s["file"])}<p class="meta">{esc(s.get("note",""))}</p></div>')

rows = "\n".join(
    f"<tr><td>{esc(c['id'])}</td><td>{esc(c['name'])}</td><td>{esc(c['result'])}</td><td>{esc(c['evidence'])}</td></tr>"
    for c in DATA["cases"])
cp_rows = "\n".join(
    f"<tr><td>{esc(c['no'])}</td><td>{esc(c['title'])}</td><td>{esc(c['result'])}</td><td>{esc(c['evidence'])}</td><td>{esc(c.get('note',''))}</td></tr>"
    for c in DATA["checkpoints"])
gap_rows = "\n".join(
    f"<tr><td>{esc(g.get('id',''))}</td><td>{esc(g.get('item',''))}</td><td>{esc(g.get('reason',''))}</td><td>{esc(g.get('next',''))}</td></tr>"
    for g in DATA.get("not_passed", [])) or "<tr><td colspan='4'>无</td></tr>"
appendix = "\n".join(f"<li>{esc(x)}</li>" for x in DATA.get("appendix", []))
html_doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{esc(DATA['title'])}</title>
<style>body{{font-family:system-ui,'PingFang SC','Microsoft YaHei',sans-serif;max-width:1100px;margin:2rem auto;padding:0 1.2rem;line-height:1.65;color:#1d2b3a}}table{{border-collapse:collapse;width:100%;margin:1rem 0}}th,td{{border:1px solid #ccd6e0;padding:.45rem .6rem;vertical-align:top;text-align:left;font-size:.92rem}}th{{background:#eef4fa}}h1{{margin-bottom:.2rem}}h2{{margin-top:2rem;border-left:4px solid #2f6fb3;padding-left:.5rem}}.meta{{color:#4b5d70;font-size:.92rem}}code{{background:#f2f5f8;padding:.05rem .25rem;border-radius:4px}}</style></head>
<body><h1>{esc(DATA['title'])}</h1>
<p class="meta">验收日期：{esc(DATA['date'])}　|　插件版本：{esc(DATA['plugin_version'])}　|　宿主：{esc(DATA['host_version'])}　|　系统：{esc(DATA['os'])}</p>
<p class="meta">原版 SD：<code>{esc(DATA['upstream_commit'])}</code>　|　分支/提交：<code>{esc(DATA['branch'])}</code> / <code>{esc(DATA['commit'])}</code>　|　包 SHA-256：<code>{esc(DATA['package_sha256'])}</code></p>
<h2>第 0 章 摘要</h2>
<p>{esc(DATA['summary'])}</p>
<p>检查点统计：通过 {stats['通过']}；真机未验证 {stats['已开发，真机未验证']}；有缺陷 {stats['已开发，有缺陷']}；缺界面入口 {stats['已开发，界面入口未做']}；等宿主接口 {stats['等宿主开放接口']}（共 {len(DATA['checkpoints'])} 项）。</p>
<h3>用例结论</h3><table><thead><tr><th>用例</th><th>名称</th><th>结论</th><th>证据 / 说明</th></tr></thead><tbody>
{rows}</tbody></table>
<h2>第 1 章 安装</h2>
<p>{esc(DATA['install'])}</p>
<h2>第 2 章 功能验收</h2>
<table><thead><tr><th>序号</th><th>检查点</th><th>结果</th><th>证据</th><th>说明</th></tr></thead><tbody>
{cp_rows}</tbody></table>
<h3>验证截图</h3>
{''.join(shots) if shots else '<p>无截图</p>'}
<h2>第 3 章 尚未通过</h2>
<table><thead><tr><th>编号</th><th>功能/项</th><th>原因与类别</th><th>下一步</th></tr></thead><tbody>
{gap_rows}</tbody></table>
<h2>第 4 章 附录</h2><ul>{appendix}</ul>
<p>{esc(DATA.get('screenshot_note',''))}</p>
</body></html>"""
(HERE / "交付报告.html").write_text(html_doc, encoding="utf-8")
print("wrote", HERE / "交付报告.html", "checkpoints", len(DATA["checkpoints"]), "cases", len(DATA["cases"]), "shots", len(DATA.get("screenshots", [])))
