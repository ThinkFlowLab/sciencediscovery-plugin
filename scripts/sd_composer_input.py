"""Playwright adapter for plain text in a disposable WorkSwarm desktop QA profile.

Consumes the QA display's clipboard. Does not submit, change application code, or
modify the persisted prompt. The caller must also check the session history.
"""
import sys


def fill_prompt(editor, prompt, *, modifier=None):
    if not prompt or editor.inner_text().strip() or editor.text_content().strip():
        raise ValueError("Use a nonempty prompt and an empty composer")
    editor.fill(prompt)
    if editor.inner_text() != prompt:
        raise ValueError("Visible prompt changed before send")
    if editor.text_content() != prompt:
        # Chromium fill can insert block elements for LF. WorkSwarm's own
        # plain-text paste handler stores real LF characters instead.
        modifier = modifier or ("Meta" if sys.platform == "darwin" else "Control")
        editor.press(modifier + "+a")
        editor.press(modifier + "+c")
        editor.fill("")
        editor.press(modifier + "+v")
    if editor.inner_text() != prompt or editor.text_content() != prompt:
        raise ValueError("Composer did not preserve the exact source prompt")
