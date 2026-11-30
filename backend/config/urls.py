"""
URL configuration for the PokéSearcher backend.

Everything under /api/ is the JSON API the React app calls. /admin/ is the
Django admin. Anything else falls through to the single-page app: the catch-
all serves the built React bundle's index.html, so client-side routes like
/pokemon/25 or /favourites keep working on a full page reload.
"""
from django.contrib import admin
from django.urls import include, path, re_path

from pokedex.views import spa_index

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("pokedex.urls")),
    # The SPA. Matches any path that is not the API, the admin, or a static
    # file, and serves the built React app's index.html (no-cache, so a
    # refresh always picks up the latest hashed bundle).
    re_path(r"^(?!api/|admin/|static/).*$", spa_index, name="spa"),
]
