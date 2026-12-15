"""Audit exact tracked blobs. Export text derivatives only, never a release archive."""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DRIVE = re.compile(r"(?i)(?<!\w)[a-z]:[\\/]+")
LOCAL = re.compile(r'(?i)(?<!\w)[a-z]:[\\/]+(?:users[\\/]+[^\\/\r\n"]+[\\/]*)?')
NAME = re.compile(r'(?i)wxid_[a-z0-9_]+|(?<=/Users/)[a-z0-9_-]+|(?<=pytest-of-)[\w.-]+')
SECRET = re.compile(r'(?i)\bsk-[a-z_0-9-]{18,}|Bearer [a-z0-9._-]{20,}|(?:OPENAI_API_KEY|ACCESS_TOKEN)=[^\s"\\]{12,}|(?:set-cookie|cookie):\s*[\w-]+=[\w.%:-]{14,}|"(?:raw_payload|provider_payload|raw_response)"\s*:\s*[\[{"]')
JUNK = re.compile(r"(^|/)(node_modules|\.venv|\.next|\.env(?!\.example)|artifacts|__pycache__|sealed)(/|$)|\.(sqlite3?|pyc|db|tsbuildinfo)(-|$)")
BINARY = {".png", ".webm", ".jpg", ".jpeg", ".gif", ".woff2"}


def scrub(s):
    return NAME.sub("<USER>", LOCAL.sub("<ROOT>/", s))


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check(out):
    out.mkdir(parents=True, exist_ok=False)
    head = git("rev-parse", "HEAD").decode().strip()
    archive = ZipFile(BytesIO(git("archive", "--format=zip", head)))
    tracked = set(archive.namelist())
    report = dict(head=head, counts=Counter(), review=[], derivatives=[], failures=[])
    counts = report["counts"]
    bad = report["failures"]

    def scan(name, data, nested=False):
        ext = Path(name).suffix.lower()
        if JUNK.search(name):
            bad.append(["unwanted", name])
        if ext == ".mp4":
            if data[4:8] != b"ftyp":
                bad.append(["invalid_video_header", name])
            else:
                counts["mp4_hash_only"] += 1
            return
        if ext in BINARY:
            counts["media_hash_only"] += 1
            return
        if ext == ".pdf":
            # Inspect actual text and metadata, never silently exempt binary reports.
            import pymupdf
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if pdf.needs_pass:
                    bad.append(["inaccessible_or_attached_content", name])
                    return
                from xml.etree import ElementTree
                for key in pdf.embfile_names():
                    xml = pdf.embfile_get(key)
                    if not re.fullmatch(r"equation-[0-9]+[.]xml",key) or len(xml)>1000000 or b"<!" in xml:
                        bad.append(["unknown_pdf_attachment", name])
                        continue
                    root = ElementTree.fromstring(xml)
                    if any(not n.tag.startswith("{http://www.w3.org/1998/Math/MathML}") for n in root.iter()):
                        bad.append(["unknown_xml_element", name])
                    scan(name+"/"+key,xml,True)
                    counts["mathml"] += 1
                text = [json.dumps(pdf.metadata, ensure_ascii=False)]
                for page in pdf:
                    body = page.get_text()
                    if not body.strip():
                        bad.append(["manual_pdf_page_review", name, page.number + 1])
                    text.extend([body, str(page.get_links())])
                    counts["pdf_pages"] += 1
                scan(name + ".txt", "\n".join(text).encode(), True)
            return
        if ext in (".docx", ".zip"):
            with ZipFile(BytesIO(data)) as z:
                for item in z.namelist():
                    if not item.endswith("/"):
                        scan(name+"/"+item, z.read(item), True)
            return
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            report["review"].append(name)
            return
        counts["nested_text" if nested else "text"] += 1
        # The loopback test assigns an expression, never a token literal.
        inspected = text
        if name == "backend/tests/compatible_server.py":
            inspected = inspected.replace("OPENAI_API_KEY=" + "os.urandom(16).hex(),", "")
            counts["reviewed_loopback_generator"] += 1
        if SECRET.search(inspected):
            bad.append(["potential_secret", name])
            return
        if not nested and (name == "README.md" or name.startswith("docs/ai-evolution/Chain-")
                           or name == "docs/ai-evolution/README.md"):
            for href in re.findall(r"\]\(([^)]+)\)", text):
                if href.startswith(("https://", "http://")):
                    continue
                if href.startswith("#"):
                    titles = re.findall(r"^#{1,6} +(.+)$", text, re.M)
                    if href[1:] not in [t.strip().lower().replace(" ", "-") for t in titles]:
                        bad.append(["broken_anchor", name, href])
                    counts["anchors"] += 1
                    continue
                path = (ROOT/name).parent/href
                rel = path.resolve().relative_to(ROOT).as_posix()
                if not (rel in tracked or rel+"/" in tracked):
                    bad.append(["broken_link", name, href])
                counts["links"] += 1
            if name == "README.md":
                for cmd in re.findall(r"\bscripts/[\w.-]+", text):
                    if cmd not in tracked:
                        bad.append(["missing_command", cmd])
        copy = scrub(text)
        if copy != text:
            if not name.startswith("docs/"):
                bad.append(["runtime_local_path", name])
                return
            if DRIVE.search(copy) or SECRET.search(copy):
                bad.append(["derivative", name])
                return
            target = out/"copies"/(sha256(name.encode()).hexdigest()[:20]+".txt")
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(copy.encode())
            report["derivatives"].append(dict(source=name, original=sha256(data).hexdigest(),
                copy=target.relative_to(out).as_posix(), digest=sha256(target.read_bytes()).hexdigest()))
        if not nested and name.startswith("docs/ai-evolution/diff/"):
            ref = Path(name).stem
            diff = git("diff", "--no-color", ref+"^", ref, "--", "backend/app", "backend/main.py",
                       "backend/evaluation", "frontend/app", "scripts")
            if data != diff:
                bad.append(["diff_mismatch", name])
            counts["diffs"] += 1

    for name in sorted(tracked):
        if not name.endswith("/"):
            counts["files"] += 1
            scan(name, archive.read(name))
    report["media"] = {n:sha256(archive.read(n)).hexdigest() for n in sorted(tracked) if Path(n).suffix in BINARY | {'.mp4'}}
    (out/"audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(head, counts, "sanitized", len(report["derivatives"]), "review", report["review"][:5], "issues", bad[:10])
    if bad or report["review"] or counts["diffs"] != 10:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    check(parser.parse_args().out)
