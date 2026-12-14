"""Offline Chromium check of three production paths using a separate simulation."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from r20 import CASES, browser_run, services, sync_playwright

ORDER = ["q_crossing_coverage", "q_works_scope", "q_location"]


def check(browser, db, out, width):
    ctx = browser.new_context(viewport={"width": width, "height": 1020}, locale="zh-CN",
                              permissions=["clipboard-read", "clipboard-write"], reduced_motion="reduce")
    page = ctx.new_page()
    errors, urls = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: urls.append(r.url))
    page.set_default_timeout(8000)
    try:
        page.goto("http://127.0.0.1:3000/", wait_until="networkidle")
        page.locator("button.copy").wait_for()
        assert not any("CN-25" in u for u in urls)
        def choose(note):
            button = page.locator(f'button[data-id="{note}"]')
            if button.is_visible():
                button.click()
            else:
                page.get_by_label("切换案例").select_option(note)
        choose("CN-25")
        panel = page.locator(".comparison")
        panel.wait_for()
        draft = page.locator(".question")
        assert draft.count() == 1 and draft.get_attribute("data-question") == ORDER[0]
        assert panel.locator("tr[data-candidate]").evaluate_all("rows=>rows.map(r=>r.dataset.candidate)") == ORDER
        assert panel.locator('tr[data-winner="true"]').count() == 1
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        panel.scroll_into_view_if_needed()
        page.screenshot(path=out/f"desk-{width}.png")
        panel.screenshot(path=out/f"matrix-{width}.png")
        questions = []
        for i, (key, action, level) in enumerate(zip(ORDER, ["L0", "T", "LN"], [2, 2, 3])):
            row = panel.locator(f'tr[data-candidate="{key}"]')
            assert row.locator("td").all_inner_texts()[:3] == [action, "1", str(level)]
            button = row.locator("button")
            button.focus()
            button.press("Enter")
            matrix = panel.locator(f'.rank-matrix[data-id="{key}"]')
            matrix.wait_for()
            hint = panel.locator(".comparison-detail > details")
            hint.locator("summary").click()
            assert hint.locator("p:visible").count() == 5 and hint.locator("p[lang=en]:visible").count() == 3
            if width == 1440:
                panel.screenshot(path=out/f"{key}.png")
            hint.locator("summary").click()
            assert matrix.locator('[data-tier="INFORMATIVE"]').count() == 2
            assert matrix.locator('[data-tier="DEGRADED_FALLBACK"]').count() == 5
            matrix.locator(".conditions").click()
            assert matrix.locator(".conditions").get_attribute("aria-expanded") == "true"
            questions.append(panel.locator(".comparison-detail > p").inner_text())
            assert draft.get_attribute("data-question") == ORDER[0]
            assert "未发送" in draft.inner_text() and not draft.locator(".reply-lab").count()
        assert questions[0] in draft.inner_text()
        draft.locator("summary").click()
        draft.locator("p[lang=en]").first.wait_for()
        assert draft.locator(".hint[lang=en]:visible").count() == 2
        assert draft.get_attribute("data-question") == ORDER[0]
        draft.screenshot(path=out/f"draft-en-{width}.png")
        draft.locator("summary").click()
        page.locator("button.copy").click()
        page.get_by_text("已复制", exact=True).first.wait_for()
        clip = page.evaluate("navigator.clipboard.readText()")
        assert questions[0] in clip and all(q not in clip for q in questions[1:]) and "q_date" not in clip
        with closing(sqlite3.connect(db)) as conn:
            rows = conn.execute("""SELECT ranking_json,decision_json,plan_json,winner
                FROM ranking_runs JOIN evidence_runs USING(run_id) JOIN action_runs USING(run_id)
                WHERE winner=?""", (ORDER[0],)).fetchall()
            raw, decision, plan, winner = rows[-1]
            assert len(rows) == [1440,1280,390].index(width) + 1
            rank = json.loads(raw)
            assert rank["order"] == ORDER and rank == json.loads(plan)["ranking"]
            assert winner == json.loads(decision)["question_id"] == ORDER[0]
        choose("4927158")
        page.locator("button.copy").wait_for()
        assert not panel.count() and not draft.count() and not errors, errors
        print(width, "PASS", ORDER, "keyboard, bilingual, clipboard, SQLite, switch", flush=True)
    except Exception:
        page.screenshot(path=out/f"error-{width}.png")
        print(errors, page.locator("body").inner_text()[:650])
        raise
    finally:
        ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prior", action="store_true", help="Also run the R20 offline browser suite")
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    with services("offline") as database, sync_playwright() as pw:
        chromium = pw.chromium.launch()
        print("Chromium", chromium.version)
        for width in (1440, 1280, 390):
            check(chromium, database, out, width)
        chromium.close()
    if args.prior:
        with services("offline") as database, sync_playwright() as pw:
            chromium = pw.chromium.launch()
            for width in (1440, 390):
                rows = browser_run(chromium, database, "offline", list(CASES), width, out, {})
                assert len(rows) == len(CASES) and all(r["status"] == "PASS" for r in rows)
            chromium.close()
