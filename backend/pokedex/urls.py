from django.urls import path
from . import views

app_name = "pokedex"

urlpatterns = [
    # Account
    path("csrf/", views.CsrfCookieAPIView.as_view(), name="csrf"),
    path("register/", views.RegisterAPIView.as_view(), name="register"),
    path("login/", views.LoginAPIView.as_view(), name="login"),
    path("logout/", views.LogoutAPIView.as_view(), name="logout"),
    path("me/", views.MeAPIView.as_view(), name="me"),
    path("me/username/", views.MeUsernameAPIView.as_view(), name="me_username"),
    path("me/avatar/", views.MeAvatarAPIView.as_view(), name="me_avatar"),
    path("me/email/", views.MeEmailAPIView.as_view(), name="me_email"),
    path("me/last-search/", views.MeLastSearchAPIView.as_view(),
         name="me_last_search"),
    path("me/password/", views.MePasswordAPIView.as_view(),
         name="me_password"),
    path("me/delete/", views.MeDeleteAPIView.as_view(), name="me_delete"),

    # Entity lists (for search suggestions)
    path("pokemon-list/", views.PokemonListAPIView.as_view(), name="pokemon_list"),
    path("move-list/", views.MoveListAPIView.as_view(), name="move_list"),
    path("games/", views.AutoGamesAPIView.as_view(), name="auto_games"),
    path("ability-list/", views.AbilityListAPIView.as_view(), name="ability_list"),
    path("nature-list/", views.NatureListAPIView.as_view(), name="nature_list"),
    path("item-list/", views.ItemListAPIView.as_view(), name="item_list"),
    path("item-effects/", views.ItemEffectsAPIView.as_view(), name="item_effects"),
    path("item-games/", views.ItemGamesAPIView.as_view(), name="item_games"),
    path("form-item/", views.FormItemAPIView.as_view(), name="form_item"),

    # Filter data for the filter bars
    path("filter-data/", views.FilterDataAPIView.as_view(), name="filter_data"),

    # Move metadata + per-form move lists
    path("move-meta/", views.MoveMetaAPIView.as_view(), name="move_meta"),
    path("form-moves/", views.FormMovesAPIView.as_view(), name="form_moves"),

    # Detail lookups (one entity by name)
    path("pokemon/", views.PokemonAPIView.as_view(), name="pokemon"),
    path("game-info/", views.GameInfoAPIView.as_view(), name="game_info"),
    path("move/", views.MoveAPIView.as_view(), name="move"),
    path("ability/", views.AbilityAPIView.as_view(), name="ability"),
    path("nature/", views.NatureAPIView.as_view(), name="nature"),
    path("item/", views.ItemAPIView.as_view(), name="item"),
    path("sprite/", views.SpriteAPIView.as_view(), name="sprite"),
    path("compare/", views.CompareAPIView.as_view(), name="compare"),

    # Favourites (auth required)
    path("favourites/", views.FavouriteListAPIView.as_view(), name="favourites"),
    path("favourites/<int:pk>/", views.FavouriteDetailAPIView.as_view(),
         name="favourite_detail"),

    # Teams (the Pokémon Team Builder)
    path("teams/", views.TeamListAPIView.as_view(), name="teams"),
    path("teams/<int:pk>/", views.TeamDetailAPIView.as_view(),
         name="team_detail"),
    path("team-coverage/", views.TeamCoverageAPIView.as_view(),
         name="team_coverage"),

    # Shared teams (share codes) + the Community Teams tab
    path("teams/share/", views.SharedTeamCreateAPIView.as_view(),
         name="team_share_create"),
    path("community-teams/", views.CommunityTeamsAPIView.as_view(),
         name="community_teams"),
    path("community-teams/<str:code>/avatar/",
         views.CommunityTeamAvatarAPIView.as_view(),
         name="community_team_avatar"),
    path("team/share/<str:code>/", views.SharedTeamDetailAPIView.as_view(),
         name="team_share_detail"),
    path("team/share/<str:code>/rate/", views.SharedTeamRateAPIView.as_view(),
         name="team_share_rate"),
]
