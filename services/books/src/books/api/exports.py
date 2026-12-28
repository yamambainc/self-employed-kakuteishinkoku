from service_platform.export import create_router

from books.api.deps import services
from books.usecase import exports
from books.usecase.context import Context

router = create_router(services, "books", lambda c: exports.listing(Context(c, "system")))
