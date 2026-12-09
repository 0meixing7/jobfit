"""ASGI 入口：``uvicorn jobfit_api.asgi:app``。

刻意与 main.py 分离，避免 import 时就创建本地 sqlite 文件（测试只 import main）。
"""

from jobfit_api.main import create_app

app = create_app()
