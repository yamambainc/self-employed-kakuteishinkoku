from service_platform.tax_rules import create_router

from filing.api.deps import services

router = create_router(services)
