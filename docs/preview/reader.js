// Only the reader UI and preferences live here. All content comes from the Markdown files.
const $ = selector => document.querySelector(selector);
const article = $("#article"), docs = $("#docs"), sections = $("#sections");
const viewer = $("#viewer"), theme = $("#theme");
const prefs = {
  get(key) {
    try { return localStorage.getItem("focusledger.reader." + key); }
    catch { return null; } // A browser may deny storage for file URLs.
  },
  set(key, value) {
    try { localStorage.setItem("focusledger.reader." + key, value); }
    catch { /* In-memory controls still work. */ }
  }
};
let dark = (prefs.get("theme") || (matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light")) === "dark";
let lang = prefs.get("language") === "en" ? "en" : "zh";
let page, headings = [], current = -1;
const expanded = new Map();
const tr = (zh, en) => lang === "zh" ? zh : en;
const offset = () => $("header").offsetHeight + 14;
const slugAt = (l, p, index) => pages[l][p].sections[index]?.[2] || "";
const urlFor = (l, p, index) => {
  const slug = slugAt(l, p, index);
  return "#" + l + "/" + p + (slug ? "/" + encodeURIComponent(slug) : "");
};
function parseURL(hash) {
  // Old downloads used #zh-章节标题 and #en-section-title.
  let raw;
  try { raw = decodeURIComponent(hash.slice(1)); } catch { raw = ""; }
  const [code, key, slug] = raw.replace(/^(en|zh)-/, "$1/home/").split("/");
  const l = ["zh", "en"].includes(code) ? code : lang;
  const p = Object.hasOwn(pages[l], key) ? key : "home";
  return [l, p, pages[l][p].sections.findIndex(h => h[2] === slug)];
}
function label(el, name) {
  el.title = name;
  el.setAttribute("aria-label", name);
}
function paint() {
  document.documentElement.classList.toggle("dark", dark);
  label(theme, dark ? tr("切换到浅色", "Use light mode") : tr("切换到深色", "Use dark mode"));
  for (const img of article.querySelectorAll("img[data-file]")) {
    img.src = images[(dark && img.dataset.dark) || img.dataset.file];
  }
}
function fill() {
  const doc = pages[lang][page];
  document.documentElement.lang = tr("zh-CN", "en");
  document.title = doc.label + " · FocusLedger";
  label($("#home"), tr("回到项目介绍", "Back to overview"));
  label(docs, tr("选择文档", "Choose a guide"));
  label(sections, tr("跳到章节", "Jump to section"));
  label($(".languages"), tr("文档语言", "Reading language"));
  label($("#viewer button"), tr("关闭大图", "Close image"));
  for (const btn of document.querySelectorAll("[data-lang]")) {
    if (btn.dataset.lang === "zh") {
      btn.textContent = tr("简体中文", "Chinese");
      btn.lang = document.documentElement.lang;
    }
    btn.setAttribute("aria-pressed", String(btn.dataset.lang === lang));
  }
  docs.replaceChildren(...Object.entries(pages[lang]).map(([key, p]) => new Option(p.label, key)));
  docs.value = page;
  sections.replaceChildren(new Option(tr("章节目录", "Contents"), "-1"),
    ...doc.sections.map(([level, name], i) => new Option("\u2002".repeat(level - 2) + name, String(i))));
  article.innerHTML = doc.body;
  headings = [...article.querySelectorAll("[data-section]")];
  article.querySelectorAll("details").forEach((el, i) => {
    el.open = Boolean(expanded.get(page)?.[i]);
  });
  paint();
}
function atEnd() {
  return scrollY > 0 && innerHeight + scrollY >= document.documentElement.scrollHeight - 2;
}
function locate() {
  const top = offset();
  let i = -1;
  while (i + 1 < headings.length && headings[i + 1].getBoundingClientRect().top < top + 2) i++;
  if (atEnd()) {
    // Several short sections can share the same final scroll position.
    if (current >= i && headings[current]) return current;
    return headings.length - 1;
  }
  return i;
}
function mark(i) {
  current = i;
  sections.options[0].textContent = i < 0 ? tr("章节目录", "Contents") : tr("回到页首", "Top of page");
  sections.value = String(i);
  if (page) {
    const url = urlFor(lang, page, i);
    if (location.hash !== url) history.replaceState(null, "", url);
  }
}
function jump(i) {
  if (headings[i]) {
    scrollBy(0, headings[i].getBoundingClientRect().top - offset());
  } else {
    scrollTo(0, 0);
  }
  mark(i);
}
// Anchor to a visible paragraph or diagram when the two sections have parallel
// layouts. Otherwise preserve relative progress through that section.
function position(i) {
  const bounds = [headings[i] || article.firstElementChild, headings[i + 1]];
  const blocks = [];
  for (let e = bounds[0]; e && e !== bounds[1]; e = e.nextElementSibling) blocks.push(e);
  const start = bounds[0].getBoundingClientRect().top;
  const end = (bounds[1] || article).getBoundingClientRect()[bounds[1] ? "top" : "bottom"];
  const index = Math.max(0, blocks.findLastIndex(b => b.getBoundingClientRect().top <= offset() + 1));
  const block = blocks[index].getBoundingClientRect();
  return {
    blocks, index, start, end,
    fraction: (offset() - start) / Math.max(end - start, 1),
    part: (offset() - block.top) / Math.max(block.height, 1)
  };
}
function translate(next) {
  if (next === lang) return;
  const atTop = scrollY < 2, clamped = atEnd();
  const i = locate(), before = position(i);
  expanded.set(page, [...article.querySelectorAll("details")].map(el => el.open));
  lang = next;
  prefs.set("language", lang);
  fill();
  if (clamped) return jump(i);
  const after = position(i);
  let y = after.start + before.fraction * (after.end - after.start);
  const same = before.blocks.length === after.blocks.length &&
    before.blocks.every((el, n) => el.tagName === after.blocks[n].tagName);
  if (same) {
    const rect = after.blocks[before.index].getBoundingClientRect();
    y = rect.top + rect.height * before.part;
  }
  if (atTop) scrollTo(0, 0);
  else scrollBy(0, y - offset());
  mark(i);
}
function navigate(hash, push = false) {
  if (viewer.open) viewer.close();
  const [l, p, i] = parseURL(hash);
  if (page) expanded.set(page, [...article.querySelectorAll("details")].map(el => el.open));
  if (push && location.hash !== hash) history.pushState(null, "", urlFor(l, p, i));
  if (p !== page || l !== lang) {
    lang = l;
    page = p;
    fill();
  }
  jump(i);
}
function zoom(img) {
  const enlarged = $("#viewer img");
  enlarged.src = img.src;
  enlarged.alt = img.alt;
  label(viewer, img.alt);
  viewer.showModal();
  viewer.scrollTo(0, 0);
}
article.addEventListener("click", event => {
  if (event.target.matches("img")) return zoom(event.target);
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (link.dataset.language) translate(link.dataset.language);
  else navigate(link.hash, true);
});
article.addEventListener("keydown", e => {
  if (e.target.matches("img") && ["Enter", " "].includes(e.key)) {
    e.preventDefault();
    zoom(e.target);
  }
});
viewer.onclick = () => viewer.close();
$("#home").onclick = () => navigate(urlFor(lang, "home", -1), true);
docs.onchange = () => navigate(urlFor(lang, docs.value, -1), true);
sections.onchange = () => navigate(urlFor(lang, page, Number(sections.value)), true);
for (const btn of document.querySelectorAll("[data-lang]")) {
  btn.onclick = () => translate(btn.dataset.lang);
}
theme.onclick = () => {
  dark = !dark;
  prefs.set("theme", dark ? "dark" : "light");
  paint();
};
history.scrollRestoration = "manual";
addEventListener("hashchange", () => navigate(location.hash));
let pending = false;
addEventListener("scroll", () => {
  if (pending) return;
  pending = true;
  requestAnimationFrame(() => {
    pending = false;
    const i = locate();
    if (i !== current) mark(i);
  });
}, {passive: true});
navigate(location.hash);
