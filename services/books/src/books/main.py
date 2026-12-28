"""uvicorn が読み込むアプリケーション。"""

from books.app import create_app
from books.settings import Settings

app = create_app(Settings.from_env(), is_scheduled=True)
