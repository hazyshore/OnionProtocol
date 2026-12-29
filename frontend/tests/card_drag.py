"""Regression test for consecutive card drags in a frameless Wails window."""
from pathlib import Path

from playwright.sync_api import sync_playwright


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page()
    page.set_content('<main><button>Card</button><aside></aside></main>')
    page.add_script_tag(path=Path(__file__).resolve().parents[1] / "card-interaction.js")
    page.evaluate("""() => {
        window.sent = [];
        window.resizes = 0;
        // Wails can retain a stale resize edge after an out-of-window move.
        window.addEventListener("mousedown", () => window.resizes++);
        const button = document.querySelector("button");
        const card = {id:"one", kind:"character"};
        const drag = window.createCardDrag({
            page:document.querySelector("main"), tree:document.querySelector("aside"),
            selected:new Map([[card.id,card]]), start(){}, transferLimit:4096,
            external:ids=>window.sent.push(ids)
        });
        drag.bind(button,()=>card);
    }""")
    for _ in range(2):
        page.locator("button").hover()
        page.mouse.down()
        page.mouse.move(-80, 45, steps=6)
        page.mouse.up()
    assert page.evaluate("sent") == [["one"], ["one"]]
    assert page.evaluate("resizes") == 0
    page.mouse.click(1, 100)
    assert page.evaluate("resizes") == 1
    browser.close()
