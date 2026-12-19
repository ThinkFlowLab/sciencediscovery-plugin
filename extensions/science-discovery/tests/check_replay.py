"""Check the zipped Evolve UI using a display-only fixture. Does not benchmark an engine."""

import json
from pathlib import Path
import shutil
import sys
import zipfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research.search_service import replay


def exercise(page, archive, method):
    # The winner need not be last. Invalid candidates may leave gaps in index.
    job = dict(
        id="fixture", winner=2, objective="Check display precision " * 7 + "last instruction",
        direction="minimize", metric="mae",
        unscoredSources=[dict(index=1, parent=0, sha="a"*64, text="raise ValueError()")],
        nodes=[
            dict(index=0, parent=None, score=0.99, test=0.04, text="baseline"),
            dict(index=2, parent=0, score=0.999999999754678, gate=1.0, test=0.0000096, text="winner"),
            dict(index=3, parent=0, score=0.999556, text="other"),
        ],
    )
    run = replay(dict(judged=[job], method=method))
    data = dict(mimeType="application/x-sd-replay",
                content=json.dumps(dict(title=job["objective"], run=run)))
    page.set_content('<div id="root"></div><script type="application/json" id="data">'
                     + json.dumps(data) + '</script>')
    assets = "plugins/research/assets/"
    page.add_style_tag(content=archive.read(assets+"reader.css").decode())
    page.add_script_tag(content=archive.read(assets+"reader.js").decode())
    page.locator(".rp-detail").wait_for(timeout=4000)
    body = page.locator("body").inner_text()
    assert "项目评估器 · mae" in body and "模型盲评" not in body
    assert "0.0000096" in body and "0.999556" in body and "0.999999999754678" in body
    assert "1−2.5e-10" in page.locator(".evolve-node-list").inner_text()
    assert "1−2.5e-10" in page.locator(".evolve-tree-score").all_text_contents()
    assert "复评得分" in body and "留出验证" not in body
    ticks = page.locator(".evolve-chart-tick")
    assert ticks.all_text_contents()[-2:] == ["0.988", "1"]
    assert page.locator(".evolve-chart-x").all_text_contents() == ["0", "2", "3"]
    page.get_by_text("完整 0–1", exact=True).click()
    assert ticks.all_text_contents()[-2:] == ["0", "1"]
    page.get_by_text("适应数据", exact=True).click()
    assert ticks.all_text_contents()[-2:] == ["0.988", "1"]
    assert "last instruction" not in body
    page.get_by_text("完整任务", exact=True).click()
    assert "last instruction" in page.locator("h2").inner_text()
    page.get_by_text("收起任务", exact=True).click()
    page.get_by_text("回放", exact=True).click()
    page.get_by_text("暂停", exact=True).click()
    assert "0.0000096" not in page.locator("body").inner_text()
    assert not page.locator(".rp-unscored").count()
    assert page.locator(".evolve-chart-x").all_text_contents() == ["0"]
    assert page.locator(".rp-scale").count() == 0
    page.locator('input[type="range"]').press("End")
    page.get_by_text("定位最优").click()
    page.locator(".rp-unscored summary").click(timeout=3000)
    assert page.locator(".rp-unscored pre").inner_text() == "raise ValueError()"
    assert "#1" not in page.locator(".evolve-node-list").inner_text()
    page.locator(".evolve-node-row").filter(has_text="#2").click(timeout=3000)
    panel = page.locator(".evolve-drawer")
    assert "候选 #2" in panel.locator("h2").inner_text()
    assert "父节点 #0" in panel.inner_text()
    assert panel.locator(".is-removed .evolve-diff-text").all_inner_texts() == ["baseline"]
    assert panel.locator(".is-added .evolve-diff-text").all_inner_texts() == ["winner"]
    page.get_by_label("放大源码").click(timeout=3000)
    assert page.locator(".evolve-source-modal .evolve-diff-text").all_inner_texts() == panel.locator(".evolve-diff-text").all_inner_texts()
    page.keyboard.press("Escape")
    assert not page.locator(".evolve-source-modal").count()
    page.get_by_label("关闭候选详情").click(timeout=3000)
    assert not panel.count()
    page.get_by_text("对照父候选").click()
    assert page.locator(".rp-detail pre").all_inner_texts() == ["winner", "baseline"]
    with page.expect_download(timeout=4000) as event:
        page.locator(".rp-detail a").click()
    assert event.value.suggested_filename == "candidate-2.py"
    assert event.value.path().read_text() == "winner"


if __name__ == "__main__":
    with zipfile.ZipFile(sys.argv[1]) as archive, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for method in ("puct", "open"):
            page = browser.new_page(viewport=dict(width=620, height=920))
            exercise(page, archive, method)
            print(method, "program replay OK")
            page.close()
        browser.close()
