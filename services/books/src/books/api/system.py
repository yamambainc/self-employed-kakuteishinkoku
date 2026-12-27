from service_platform.system import create_router

from books.api.deps import services

router = create_router(services)
