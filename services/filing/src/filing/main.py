"""uvicorn が読み込むアプリケーション。"""

from filing.app import create_app
from filing.settings import Settings

app = create_app(Settings.from_env(), is_scheduled=True)
