"""Read-only browser regression. Requires Playwright with Chromium and DOTA_KEY: the imported Timbersaw match it was written for.

DOTA_URL overrides the server. SHOTS=<dir> also saves screenshots of every screen in both themes.
"""
import os
from playwright.sync_api import sync_playwright, expect

base = os.getenv("DOTA_URL", "http://192.168.0.5:8765")
url = base + "/?key=" + os.environ["DOTA_KEY"]
shots = os.getenv("SHOTS")
# Headless software rendering of the map is several times slower than a real browser.
expect.set_options(timeout=20_000)

with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--no-proxy-server"])
    page = browser.new_page(viewport=dict(width=1440, height=900))
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text + " " + str(m.location)))
    page.goto(url, wait_until="domcontentloaded")

    # The coach is stubbed here: the review button is checked without spending a model call.
    asked = []

    def coach(route):
        if route.request.method == "POST":
            asked.append(route.request.post_data_json)
            route.fulfill(content_type="application/x-ndjson", body='{"text": "ТВОЯ ОШИБКА: проверка"}\n')
        else:
            route.fulfill(json=dict(ready=True, busy=False, messages=[], played=[]))

    page.route("**/personal/chat*", coach)

    # One episode opened from the review: the whole fight is summed up before any detail,
    # and what the review said about it stays next to the map.
    expect(page.locator("#redo")).to_be_visible()
    said = page.locator(".moment p").nth(1).inner_text()
    page.locator(".moment button").nth(1).click()
    expect(page.locator("#note")).to_contain_text(said[:60])
    expect(page.locator("#play")).to_have_attribute("aria-label", "Смотреть")
    expect(page.locator("#rate")).to_have_value(".5")
    expect(page.locator("#summary")).to_contain_text("Ты умер в")
    page.get_by_role("button", name="Разобрать драку").click()
    expect(page.locator("#review")).to_contain_text("ТВОЯ ОШИБКА")
    assert asked[0]["message"].startswith("Разбери драку ") and len(asked[0]["fight"]) == 2, asked
    page.unroute("**/personal/chat*")

    # What the heroes of this fight pressed and what stopped the player; a row opens its second.
    rows = page.locator("#moments")
    expect(rows).to_contain_text("Black Hole")
    expect(rows).to_contain_text("на тебе")
    # A death says who killed whom.
    expect(rows).to_contain_text("убил")
    rows.locator("button", has_text="Black Hole").first.click()
    expect(page.locator("#clock")).to_contain_text("46:0")
    before = page.locator("#clock").inner_text()
    page.click("#play")
    expect(page.locator("#play")).to_have_attribute("aria-label", "Пауза")
    page.wait_for_function("t => document.querySelector('#clock').textContent !== t", arg=before)
    page.click("#play")
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("#summary")).to_contain_text("Ты умер в")
    for camera in ("За мной", "Вся карта", "За файтом"):
        page.get_by_role("button", name=camera).click()
    page.click("#more summary")
    expect(page.locator("#buttons")).to_contain_text("Chakram")
    expect(page.locator("#buttons")).not_to_contain_text("Plate Mail")

    # One line to choose a fight, the full list behind it.
    page.click("#fight")
    page.get_by_role("button", name="Где ты умер").click()
    page.locator("#episodes [data-fight]", has_text="15:").first.click()
    expect(page.locator("#clock")).to_contain_text("15:")
    expect(page.locator("#summary")).to_contain_text("Ты умер в")
    expect(page.locator("#episodes [data-fight]")).to_have_count(0)

    # Who carried and who threw, for both teams.
    page.click("#tab-verdict")
    expect(page.locator("#verdict-good")).to_contain_text("Тащил до конца")
    expect(page.locator("#verdict-bad")).to_contain_text("Заруинил")
    page.get_by_role("button", name="Враги").click()
    expect(page.locator("#verdict-good")).to_contain_text("Выиграл им игру")

    # Tabs, back button, dialogs.
    page.click("#tab-why")
    expect(page.get_by_text("Где сломалась игра")).to_be_visible()
    expect(page.get_by_text("Тайминги ключевых слотов")).to_be_visible()
    expect(page.get_by_role("heading", name="Твой нетворс против")).to_be_visible()
    page.get_by_role("button", name="Команда vs враги").click()
    expect(page.get_by_role("heading", name="Преимущество команды по золоту")).to_be_visible()
    page.click("#tab-blame")
    expect(page.get_by_text("Твоя дуэль")).to_be_visible()
    expect(page.get_by_text("Кто тебя убивал")).to_be_visible()
    expect(page.get_by_text("Твоя сборка")).to_be_visible()
    page.go_back()
    expect(page.get_by_text("Где сломалась игра")).to_be_visible()
    page.click("#tab-analysis")
    expect(page.locator(".moment")).to_have_count(3)
    page.click("#account")
    expect(page.locator("#history")).to_contain_text("Доступно")
    page.keyboard.press("Escape")
    page.click("#new")
    expect(page.locator("dialog[open] input[name=mid]")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)

    # Deleting asks first; saying no keeps the match.
    title = page.locator("#title").inner_text()
    page.once("dialog", lambda d: d.dismiss())
    page.click("#remove")
    expect(page.locator("#title")).to_have_text(title)

    # Theme survives a reload.
    theme = page.evaluate("document.documentElement.dataset.theme")
    page.click("#theme")
    other = page.evaluate("document.documentElement.dataset.theme")
    assert other != theme
    page.reload(wait_until="domcontentloaded")
    assert page.evaluate("document.documentElement.dataset.theme") == other

    # Chat opens and shows either the input or the sign-in steps. Nothing is sent.
    page.click("#ask-top")
    expect(page.locator("[data-coach]")).to_be_visible()
    expect(page.locator("[data-coach] .skeleton")).to_have_count(0)
    page.get_by_role("button", name="Закрыть чат").click()
    expect(page.locator("[data-coach]")).to_have_count(0)

    # In-game help: a pasted screenshot is attached, the setup file downloads. Nothing is sent to the model.
    page.click("#golive")
    expect(page.locator("#known")).to_be_visible()
    page.evaluate(
        """async () => {
            const canvas = document.createElement('canvas'); canvas.width = canvas.height = 200;
            const blob = await new Promise((done) => canvas.toBlob(done, 'image/png'));
            const data = new DataTransfer(); data.items.add(new File([blob], 'tab.png', {type: 'image/png'}));
            document.body.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: data}));
        }"""
    )
    expect(page.locator("#live figure")).to_have_count(1)
    page.get_by_role("button", name="Убрать скриншот").click()
    expect(page.locator("#live figure")).to_have_count(0)
    setup = page.request.get(base + "/live/config")
    assert setup.ok and '"uri"' in setup.text() and "/gsi" in setup.text()
    page.locator("[data-game]:visible", has_text="Timbersaw").first.click()
    # The address changes once the match has loaded.
    page.wait_for_url("**/?key=*")
    expect(page.locator("#title")).to_have_text("Timbersaw")
    page.go_back()
    expect(page.locator("#live")).to_be_visible()
    page.locator("[data-game]:visible", has_text="Timbersaw").first.click()
    expect(page.locator("#title")).to_have_text("Timbersaw")

    # No horizontal scroll on any screen at any width.
    for width in (320, 390, 768, 1024, 1360, 1920):
        page.set_viewport_size(dict(width=width, height=800))
        for tab in ("watch", "why", "blame", "verdict", "analysis"):
            page.click("#tab-" + tab)
            wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            assert wide <= 0, f"{tab} overflows by {wide}px at {width}"

    page.set_viewport_size(dict(width=390, height=844))
    page.click("#menu")
    page.locator("[data-game]:visible", has_text="Juggernaut").first.click()
    expect(page.locator("#title")).to_have_text("Juggernaut")

    if shots:
        for theme in ("dark", "light"):
            for size in ((1440, 900), (390, 844)):
                page.set_viewport_size(dict(width=size[0], height=size[1]))
                for tab in ("analysis", "watch", "why", "blame"):
                    page.goto(url + ("&view=" + tab if tab != "analysis" else ""))
                    page.evaluate(f"localStorage.theme='{theme}'; document.documentElement.dataset.theme='{theme}'")
                    page.wait_for_timeout(2500)
                    page.screenshot(path=f"{shots}/{theme}-{size[0]}-{tab}.png", full_page=True)
                page.goto(url)
                page.click("#ask-top" if size[0] >= 1024 else "#ask")
                page.wait_for_timeout(1500)
                page.screenshot(path=f"{shots}/{theme}-{size[0]}-chat.png")

    assert not errors, errors
    browser.close()
    print("OK: replay, fight picker, verdict, tabs, dialogs, theme, chat panel, responsive layout")
