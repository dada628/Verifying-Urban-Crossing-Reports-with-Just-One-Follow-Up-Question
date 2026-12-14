"""在解压后的本地入口实际点击消息和导航并检查小屏。"""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from 协作定位 import evidence

if not __debug__:
    raise RuntimeError("请启用断言")
rest = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])
out.mkdir(exist_ok=True,parents=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    print('Chromium',browser.version)
    for width in (1440,390):
        events = []
        page=browser.new_page(viewport=dict(width=width,height=920))
        page.on("pageerror",lambda err:events.append(str(err)))
        page.on('request',lambda r:events.append(r.url) if not r.url.startswith('file:') else None)
        page.goto((rest/'打开这里.html').as_uri())
        page.set_default_timeout(4500)
        assert page.locator('details').count()==84
        assert page.locator('header a').first.get_attribute('href')=='技术报告.pdf'
        assert page.locator('.steps a').evaluate_all('a=>a.map(el=>el.hash)')==['#page=19','#page=20','#page=21']
        width_js='document.documentElement.scrollWidth<=innerWidth'
        assert page.evaluate(width_js)
        page.screenshot(path=str(out/f'入口-{width}.png'))
        field=page.get_by_role('searchbox')
        field.fill('q_date')
        assert page.locator('details:visible').count()==5
        field.fill('不存在的关键词-230103')
        assert page.locator('details:visible').count()==0
        checked=0
        for ch in evidence():
            page.get_by_role('link',name=ch['id'],exact=True).click()
            for index,q in enumerate(ch['anchors']):
                dest=f'{q["tag"]}-{q["position"]}'
                jump=page.locator(f'#{ch["id"]} a.quote').nth(index)
                assert jump.get_attribute('href')=='#'+dest
                jump.click()
                target=page.locator('#'+dest)
                assert target.evaluate('(x)=>x.open') and target.is_visible() and field.input_value()==''
                assert q['quote'] in target.locator('pre').text_content()
                assert q['source_sha256'] in target.text_content() and page.evaluate(width_js)
                assert page.locator('output').text_content()=='84 条消息'
                checked+=1
                target.locator('summary').click()
        assert checked==21 and not events,events
        field.focus()
        page.keyboard.type('q_date')
        page.keyboard.press('Escape')
        assert page.locator('details:visible').count()==84
        print('PASS',width,'4 groups, 21 source clicks, 84 records, q_date=5, Esc resets, overflow=0, external=0')
        page.close()
    browser.close()
