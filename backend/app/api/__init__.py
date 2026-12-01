from fastapi import APIRouter

from app.api import alerts, auth, authors, catalog, categories, interests, items, meta, people, sources, tracked

api_router = APIRouter(prefix="/api")
api_router.include_router(meta.router)
api_router.include_router(auth.router)
api_router.include_router(alerts.router)
api_router.include_router(catalog.router)  # before sources: /sources/discover must not hit /sources/{id}
api_router.include_router(categories.router)
api_router.include_router(sources.router)
api_router.include_router(items.router)
api_router.include_router(authors.router)
api_router.include_router(people.router)
api_router.include_router(interests.router)
api_router.include_router(tracked.router)
