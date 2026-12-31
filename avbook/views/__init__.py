"""avbook/views/ —— 纯 HTML 视图包（不 import db / userdb / config，零文件 IO）。

按页面直接导入子模块，例如 `from avbook.views import detail_page`（子模块）与
`detail_page.detail_page(...)`（函数）；本文件不再 re-export 函数，避免遮蔽子模块名。
"""
