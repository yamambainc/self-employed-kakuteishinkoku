"""uvicorn が読み込むアプリケーション。"""

from exporter.app import create_app
from exporter.settings import Settings

app = create_app(Settings.from_env())
