# FocusLedger · 离线双语预览

[English](README.md)

在仓库根目录运行以下命令。Python 3.11 及以上版本可用。仅文档构建需要 `markdown-it-py` 和 `beautifulsoup4`。

```powershell
python -m pip install markdown-it-py beautifulsoup4
python docs/preview/build.py "$HOME\Downloads\FocusLedger-README-Preview.html"
```

更新同一份预览时加 `--replace`。打开生成的 HTML，选择文档和章节。顶部的语言按钮会保留阅读位置和已展开的内容。页面把语言和主题偏好保存在允许本地存储的浏览器中，链接中的语言和章节优先。英文配图使用模拟数据和为文档翻译的界面文字，实际看板目前使用中文。

## 维护

- 两种语言的标题层级和顺序应一致。构建脚本检查标题结构、内部链接和本地插图。翻译后请手动核对各章节对应关系。
- 仅使用可信的本地仓库构建。预览包含图片和八组双语文档，源码及未收录文档链接指向本机文件。请勿把生成的 HTML 提交到仓库。
