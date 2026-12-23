# FocusLedger · Offline bilingual reader

[Simplified Chinese](README_ZH.md)

Run these commands from the repository root with Python 3.11 or newer. The two packages are documentation tools only.

```powershell
python -m pip install markdown-it-py beautifulsoup4
python docs/preview/build.py "$HOME\Downloads\FocusLedger-README-Preview.html"
```

Add `--replace` to update an existing preview. Open the HTML file, choose a guide and section, then switch languages in the toolbar. The reader keeps the current passage and expanded details in view. It remembers language and theme when the browser permits local storage. A link to a specific language and section takes precedence. The English examples use synthetic data with labels translated for the guide. The live dashboard currently uses Chinese.

## Maintenance

- Keep the heading order and levels aligned across each pair. The builder checks heading structure, internal links and local image references. Review translated headings for meaning.
- Build only from a trusted checkout. Images and eight document pairs are embedded. Source links and other unbundled references point to the local checkout. Keep the generated HTML outside the repository.
