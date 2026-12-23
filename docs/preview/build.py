"""Build the local bilingual reader from the checked-in Markdown and images."""
from __future__ import annotations

import argparse
import base64
import json
import re
import struct
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAGES = {
    "home": ("README", "Overview", "项目介绍"),
    "cli": ("docs/CLI_USAGE", "CLI guide", "命令手册"),
    "architecture": ("docs/ARCHITECTURE", "Architecture", "系统架构"),
    "screens": ("docs/SCREENSHOTS", "Screenshots", "屏幕截图"),
    "mail": ("docs/PERSONAL_BENCH", "Mail and backtesting", "邮箱与回测"),
    "day": ("docs/OBSERVATIONS", "Daily observations", "多源时间线"),
    "proposal": ("docs/PROJECT_PROPOSAL", "Proposal", "项目提案"),
    "phases": ("docs/DEVELOPMENT_PHASES", "Development phases", "开发阶段"),
}
FILES = {
    (ROOT / (name + suffix)).resolve(): (lang, key)
    for key, (name, _, _) in PAGES.items()
    for lang, suffix in (("en", ".md"), ("zh", "_ZH.md"))
}
MD = MarkdownIt("commonmark", {"html": True}).enable("table")


def address(lang, key, slug=""):
    return f"#{lang}/{key}" + (f"/{slug}" if slug else "")


def load_image(path, images):
    key = path.relative_to(ROOT / "docs" / "images").as_posix()
    if key not in images:
        data = path.read_bytes()
        if path.suffix == ".svg":
            svg = ElementTree.fromstring(data)
            width, height = map(int, (svg.attrib["width"], svg.attrib["height"]))
            mime = "svg+xml"
        elif path.suffix == ".png":
            width, height = struct.unpack(">II", data[16:24])
            mime = "png"
        else:
            raise ValueError(f"Unsupported image format for {path}")
        images[key] = (f"data:image/{mime};base64," + base64.b64encode(data).decode(), width, height)
    return key


def check_english(text, source):
    if re.search(r"[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]", text):
        raise ValueError(f"Unexpected CJK text in English content from {source}")


def parse(path, lang, key, images, links):
    source = path.read_text(encoding="utf-8")
    if lang == "en":
        check_english(source, path.name)
    soup = BeautifulSoup(MD.render(source), "html.parser")
    # The reader's persistent language and section controls replace GitHub's static switch.
    if key == "home":
        soup.select_one("p[align] br").replace_with("")
        for tag in list(soup.select_one("p[align]").contents):
            if tag.name == "a" and tag["href"].startswith("#"):
                break
            tag.extract()
        menu = soup.select_one("details")
        if menu and menu.select_one('a[href*="README"][href*="#"]'):
            menu.decompose()

    sections = []
    seen = set()
    for heading in soup.select("h2,h3,h4"):
        title = heading.get_text(strip=True)
        base = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        slug = base
        n = 0
        while slug in seen:
            n += 1
            slug = f"{base}-{n}"
        seen.add(slug)
        heading["data-section"] = slug
        sections.append((int(heading.name[1]), title, slug))

    for a in soup.select("a[href]"):
        url = urlsplit(a["href"])
        if url.scheme in {"http", "https", "mailto"}:
            continue
        if url.scheme or url.netloc:
            raise ValueError(a["href"])
        target = (path.parent / unquote(url.path)).resolve() if url.path else path
        if not target.is_relative_to(ROOT) or not target.exists():
            raise ValueError(f"{path.name} links to missing local file {a['href']}")
        if target in FILES:
            dest, page = FILES[target]
            fragment = unquote(url.fragment)
            links.append((path.name, dest, page, fragment))
            a["href"] = address(dest, page, fragment)
            if page == key and lang != dest and not fragment:
                a["data-language"] = dest
        elif a.find("img"):
            a.unwrap()
        else:
            a["href"] = target.as_uri() + ("#" + url.fragment if url.fragment else "")

    # Text inside a PNG is opaque to the Markdown renderer. Require an explicit
    # language variant for workspace captures and check both SVG theme variants.
    if lang == "en":
        for tag in soup.select("img[src], source[srcset]"):
            asset_path = path.parent / (tag.get("src") or tag["srcset"])
            if asset_path.name.startswith("workspace-") and not asset_path.name.endswith("-en.png"):
                raise ValueError(f"Expected English workspace image in {path.name}")
            if asset_path.suffix == ".svg":
                check_english(asset_path.read_text(encoding="utf-8"), asset_path.name)
    for source in soup.select("picture source"):
        source.parent.img["data-dark"] = load_image((path.parent / source["srcset"]).resolve(), images)
        source.decompose()
    for img in soup.select("img"):
        asset = load_image((path.parent / img["src"]).resolve(), images)
        _, width, height = images[asset]
        img["data-file"] = asset
        del img["src"]
        img["width"], img["height"] = str(width), str(height)
        img["tabindex"], img["role"] = "0", "button"

    for table in soup.select("table"):
        if not table.find("img"):
            wrap = soup.new_tag("div")
            wrap["class"] = "scroll"
            table.wrap(wrap)
    return {"body": str(soup), "sections": sections, "label": PAGES[key][1 if lang == "en" else 2]}


def build():
    images, links = {}, []
    pages = {"en": {}, "zh": {}}
    for path, (lang, key) in FILES.items():
        pages[lang][key] = parse(path, lang, key, images, links)
    # Section order is the translation key. Catch missing translations before publishing.
    for key in PAGES:
        depths = [[level for level, _, _ in pages[l][key]["sections"]] for l in pages]
        if depths[0] != depths[1]:
            raise ValueError(f"Heading structure differs in the two versions of {key}")
    for source, lang, key, fragment in links:
        if fragment and not any(h[2] == fragment for h in pages[lang][key]["sections"]):
            raise ValueError(f"{source} has no destination for {key}#{fragment}")
    payload = json.dumps([pages, {k: v[0] for k, v in images.items()}], ensure_ascii=False)
    template = (HERE / "index.template.html").read_text(encoding="utf8")
    script = (HERE / "reader.js").read_text(encoding="utf8")
    print(f"{len(PAGES)} pairs, {sum(len(p['sections']) for p in pages['en'].values())} "
          f"paired sections, {len(links)} internal links, {len(images)} images")
    return template.replace("/* READER */", script).replace("/* DATA */", payload.replace("<", "\\u003c"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="HTML preview destination outside the repository")
    parser.add_argument("--replace", action="store_true", help="replace an earlier preview")
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.suffix.lower() != ".html" or dest.is_relative_to(ROOT):
        parser.error("Choose an HTML file outside the repository")
    if dest.exists() and not args.replace:
        parser.error("Destination exists. To update your local copy, use --replace")
    output = build()
    dest.write_text(output, encoding="utf-8")
    print(dest)
