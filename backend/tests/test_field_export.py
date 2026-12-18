from backend.app.t04 import render
from backend.app.t04.store import markdown
from backend.tests.test_t04 import packet
from backend.tests.test_r28 import form, NOW, RUN
from backend import custom_input, custom_review


def test_independent_draft_leads_with_work():
    review,snapshot=custom_input.freeze(form(),NOW)
    result=dict(custom_review.stages(review,snapshot,RUN))
    for lang in ("zh","en"):
        sheet=result["T04"][lang]
        doc=sheet["markdown"]
        assert doc.index(sheet["tasks"][0]["text"]) < doc.index("CUSTOM_LIVE_INPUT")
        assert "sha256:" not in doc[:doc.index(sheet["tasks"][-1]["text"])]
        assert snapshot["input_fingerprint"] in doc
        assert review.allowed_segments[0].text in doc


def test_field_sheet_and_older_markdown_remain_separately_verifiable():
    p=packet("CN-01")
    zh,en,_=render(p,p.handoff)
    for sheet in (zh,en):
        new,old=markdown(sheet),markdown(sheet,original=True)
        assert new!=old and old.splitlines()[-9:]==new.splitlines()[-9:]
        for line in sheet.handoff.next_actions:
            assert line.partition(" · ")[2] in new
        assert new.index("1. ") < new.index("DOMAIN_EXTENSION_DEMO")
        q=sheet.handoff.question
        assert new.count(q.zh if sheet is zh else q.en)==1
        assert sheet.input_fingerprint in new
