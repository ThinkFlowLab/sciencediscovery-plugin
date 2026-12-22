"""Open Markdown and multi-sheet XLSX in the bundled reader (requires Playwright)."""
import base64
import io
import json
import shutil
import sys
import zipfile

from openpyxl import Workbook
from playwright.sync_api import sync_playwright

archive_path = sys.argv[1]
md = "# 验证报告\n\nMarkdown 预览正文 alpha-42\n"
wb = Workbook()
ws1 = wb.active
ws1.title = "第一页"
ws1["A1"] = "alpha-sheet-one"
ws2 = wb.create_sheet("第二页")
ws2["A1"] = "beta-sheet-two"
buf = io.BytesIO()
wb.save(buf)
xlsx_data = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(buf.getvalue()).decode()

def load(page, archive, payload):
    page.set_content('<div id="root"></div><script type="application/json" id="data">' + payload + '</script>')
    page.add_style_tag(content=archive.read("plugins/research/assets/reader.css").decode())
    page.add_script_tag(content=archive.read("plugins/research/assets/reader.js").decode())

with zipfile.ZipFile(archive_path) as archive, sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    load(page, archive, json.dumps(dict(name="report.md", content=md), ensure_ascii=False).replace("<", r"\u003c"))
    page.get_by_text("Markdown 预览正文 alpha-42", exact=False).wait_for()
    page.get_by_role("button", name="源文").click()
    page.locator("pre").filter(has_text="# 验证报告").wait_for()
    page.get_by_role("button", name="预览").click()
    page.get_by_text("Markdown 预览正文 alpha-42", exact=False).wait_for()
    print("Markdown open/body/source toggle OK", flush=True)
    load(page, archive, json.dumps(dict(name="book.xlsx", dataUrl=xlsx_data), ensure_ascii=False))
    page.get_by_role("tablist", name="book.xlsx").wait_for()
    assert page.locator(".sheet-tab").all_inner_texts() == ["第一页", "第二页"]
    page.get_by_text("alpha-sheet-one", exact=False).wait_for()
    page.get_by_role("tab", name="第二页").click()
    page.get_by_text("beta-sheet-two", exact=False).wait_for()
    print("XLSX multi-sheet render/switch OK", flush=True)
    assert not errors, errors
    browser.close()
