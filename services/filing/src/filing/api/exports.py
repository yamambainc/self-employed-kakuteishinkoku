from service_platform.export import create_router

from filing.api.deps import services
from filing.usecase import exports
from filing.usecase.context import Context

router = create_router(services, "filing", lambda c: exports.listing(Context(c, "system")))
