"""在 Firefox 自带的 PDF.js 中点击目录和图号，不读取外部站点。接受已解压的 PDF。"""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

if not __debug__:
    raise RuntimeError("请启用断言")
base = Path(__file__).resolve().parent
pdf = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else base.parent / "技术报告/历史记录/冲刺02/只补问一句-技术报告-冲刺02.pdf"
proof = Path(sys.argv[2]) if len(sys.argv) > 2 else None
if proof:
    proof.mkdir(parents=True, exist_ok=True)

with sync_playwright() as pw:
    browser = pw.firefox.launch(headless=True, firefox_user_prefs={"pdfjs.disabled": False})
    print("Firefox", browser.version)
    for label, source, idx, expected, points in [
        ("A.4", 2, -1, 19, (70, 100)), ("A1bc", 8, 0, 19, (400, 425)),
        ("A1a", 8, 1, 19, (140, 165)), ("A2", 10, 0, 20, (70, 100)),
        ("A3", 10, 1, 21, (70, 100))
    ]:
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        page.set_default_timeout(10000)
        page.goto(pdf.as_uri() + f"#page={source}&zoom=105", wait_until="domcontentloaded")
        page.wait_for_function("p => +document.querySelector('#pageNumber')?.value === p", arg=source)
        links = page.locator(f'.page[data-page-number="{source}"] .annotationLayer a')
        links.first.wait_for(state="attached")
        assert links.count() == (66 if source == 2 else 2)
        ref = links.nth(idx)
        dest = ref.evaluate("el=>JSON.parse(decodeURIComponent(el.hash.slice(1)))")
        assert dest[1]["name"] == "XYZ"
        y = round(841.92-dest[3], 1)
        assert points[0] <= y <= points[1], (label, y)
        ref.click()
        page.wait_for_function("p=>+document.querySelector('#pageNumber').value===p", arg=expected)
        target = page.locator(f'.page[data-page-number="{expected}"]')
        target.locator("canvas").first.wait_for()
        page.wait_for_function("""([p,y]) => {
           const r=document.querySelector('.page[data-page-number="'+p+'"]').getBoundingClientRect();
           const top = r.top + y * r.height / 841.92;
           return top>=0 && top<innerHeight-25;
        }""", arg=[expected,y])
        if proof:
            page.screenshot(path=str(proof/(label+".png")))
        print("PASS", label, source, "->", page.locator("#pageNumber").input_value(), "y", y)
        page.close()
    browser.close()
