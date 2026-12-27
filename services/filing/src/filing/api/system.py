from service_platform.system import create_router

from filing.api.deps import services

router = create_router(services)
