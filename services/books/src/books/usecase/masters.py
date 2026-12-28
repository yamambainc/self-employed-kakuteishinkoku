"""つなぎの再エクスポート。usecase/consumption_tax.py が accounts を使うようになったら消す。"""

from books.types.accounts import ReadOnlyRole as ReadOnlyRole
from books.usecase.accounts import role_account as role_account
