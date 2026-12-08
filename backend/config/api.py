"""The HTTP API. Its OpenAPI schema is the contract the web client's types are generated from."""

from __future__ import annotations

from django.conf import settings
from ninja import NinjaAPI
from ninja.security import django_auth

from apps.accounts.api import router as auth_router
from apps.applications.api import router as applications_router
from apps.cv.api import details_router as cv_details_router
from apps.cv.api import router as application_help_router
from apps.cv.forms_api import facts_router as cv_facts_router
from apps.cv.forms_api import router as application_form_router
from apps.documents.api import router as documents_router
from apps.experience.api import router as experience_router
from apps.llm.api import router as ai_router
from apps.llm.settings_api import router as ai_settings_router
from apps.mail.api import router as mail_router
from apps.mail.inbox import router as inbox_router
from apps.notifications.api import channels_router
from apps.notifications.api import router as notifications_router
from apps.operations.api import router as operations_router
from apps.postings.api import router as captures_router
from apps.profiles.api import router as profile_router
from apps.profiles.api import searches_router, tracks_router
from apps.profiles.watchlist import companies_router, watchlist_router
from apps.ranking.api import hidden_router, reviews_router
from apps.ranking.api import router as feed_router
from apps.ranking.labels import router as labels_router

api = NinjaAPI(
    title="job-seeker",
    version="0.1.0",
    # Session cookie authentication on every route unless the route opts out. It also enforces
    # the CSRF token on every write.
    auth=django_auth,
    # The interactive docs are a development tool; the schema itself is in the repository.
    docs_url="/docs" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

api.add_router("/auth", auth_router)
api.add_router("/profile", profile_router)
api.add_router("/tracks", tracks_router)
api.add_router("/searches", searches_router)
api.add_router("/companies", companies_router)
api.add_router("/watchlist", watchlist_router)
api.add_router("/feed", feed_router)
api.add_router("/hidden-companies", hidden_router)
api.add_router("/reviews", reviews_router)
api.add_router("/labels", labels_router)
api.add_router("/experience", experience_router)
api.add_router("/applications", applications_router)
# Documents are reached through their application, so they share its prefix.
api.add_router("/applications", documents_router)
# Application help (the posting's analysis, the tailored CV) belongs to an application too.
api.add_router("/applications", application_help_router)
# An application form's questions and answers, and the facts code answers them from.
api.add_router("/applications", application_form_router)
api.add_router("/cv", cv_details_router)
api.add_router("/cv", cv_facts_router)
api.add_router("/captures", captures_router)
api.add_router("/notifications", notifications_router)
api.add_router("/channels", channels_router)
api.add_router("/mail", mail_router)
# What each message would change, and the decision on it, under the same prefix.
api.add_router("/mail", inbox_router)
api.add_router("/operations", operations_router)
api.add_router("/ai", ai_router)
api.add_router("/ai/settings", ai_settings_router)
