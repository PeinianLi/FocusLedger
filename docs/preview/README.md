# FocusLedger · 离线双语预览 / Offline bilingual reader

在仓库根目录运行以下命令。Python 3.11 及以上版本可用。仅文档构建需要 `markdown-it-py` 和 `beautifulsoup4`。

Run these commands from the repository root with Python 3.11 or newer. The two packages are documentation tools only.

```powershell
python -m pip install markdown-it-py beautifulsoup4
python docs/preview/build.py "$HOME\Downloads\FocusLedger-README-Preview.html"
```

更新同一份预览时加 `--replace`。打开生成的 HTML，选择文档和章节。顶部的语言按钮会保留阅读位置和已展开的内容。页面把语言和主题偏好保存在允许本地存储的浏览器中，链接中的语言和章节优先。截图保留原始界面，名称对照表见「看板预览」。

Add `--replace` to update an existing preview. Open the HTML file, choose a guide and section, then switch languages in the toolbar. The reader keeps the current passage and expanded details in view. It remembers language and theme when the browser permits local storage. A link to a specific language and section takes precedence. Screenshots retain the actual interface. See the glossary under Gallery.

## 维护 / Maintenance

- 两种语言的标题层级和顺序应一致。构建脚本检查标题结构、内部链接和本地插图。翻译后请手动核对各章节对应关系。
- Keep the heading order and levels aligned across each pair. The builder checks heading structure, internal links and local image references. Review translated headings for meaning.
- 仅使用可信的本地仓库构建。预览包含图片和八组双语文档，源码及未收录文档链接指向本机文件。请勿把生成的 HTML 提交到仓库。
- Build only from a trusted checkout. Images and eight document pairs are embedded. Source links and other unbundled references point to the local checkout. Keep the generated HTML outside the repository.
