from typing import Literal

from fastapi import APIRouter
from service_platform.api import Output

router = APIRouter(tags=["システム"])


class Health(Output):
    status: Literal["ok"]


@router.get("/health", operation_id="getHealth", summary="起動の確認")
def health() -> Health:
    return Health(status="ok")
