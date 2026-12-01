import secrets
import string

from django.conf import settings
from django.db import models, transaction

# Characters for a share code. Chosen to avoid letters/digits that are easy to
# confuse when a human reads the code off a screen (no I/1, O/0, l, S/5...).
_SHARE_ALPHABET = "234679ABCDEFGHJKLMNPQRTUVWXY"


def generate_share_code(n=8):
    """A short, unambiguous code for sharing a team by link."""
    return "".join(secrets.choice(_SHARE_ALPHABET) for _ in range(n))


class Favourite(models.Model):
    """Something a signed-in user has bookmarked so they can find it again
    quickly. `kind` is one of: pokemon, move, ability, item, sprite, compare.
    `item_id` is the stable identifier for that entry (a PokeAPI name for most
    kinds; a `mode:a~b` key for a comparison)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favourites",
    )
    kind = models.CharField(max_length=32, default="pokemon")
    item_id = models.CharField(max_length=128)
    name = models.CharField(max_length=64)
    sprite = models.CharField(max_length=512, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind", "item_id"],
                name="one_favourite_per_user_and_item",
            ),
        ]

    def as_dict(self):
        """The shape the React app works with. `id` is the row's primary key
        (what the DELETE route takes); `kind` + `item_id` are the stable
        identity the front end uses to match a favourite to an entry."""
        return {
            "id": self.id,
            "kind": self.kind,
            "item_id": self.item_id,
            "name": self.name,
            "sprite": self.sprite,
            "created": self.created.isoformat(),
        }

    def __str__(self):
        return f"{self.kind}:{self.item_id}"


class UserProfile(models.Model):
    """Extra per-account data the auth user model doesn't carry. `avatar` is
    the user's profile picture, stored as a base64 data URL (the front end
    resizes it to a small square before sending). Keeping it in the database
    rather than a file means the app never has to serve a media directory,
    which matters in production where the code directory is read-only."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    avatar = models.TextField(blank=True, default="")
    # A larger, higher-quality copy of the same picture, shown only when the
    # picture is opened full size. `avatar` stays small and compressed so the
    # lists (Community cards, the header) stay light.
    avatar_large = models.TextField(blank=True, default="")
    # The last thing the user looked up (the "last search" feature, §30).
    # `last_search_kind` is one of the search-page kinds (pokemon, move,
    # ability, item, nature, sprite) and `last_search_name` is the term they
    # searched. Stored server-side so it survives across sessions/devices;
    # anonymous visitors keep theirs in the browser's sessionStorage instead.
    last_search_kind = models.CharField(max_length=32, blank=True, default="")
    last_search_name = models.CharField(max_length=128, blank=True, default="")
    # The last search of EACH tab: {kind: name}. Every tab shows its own.
    last_searches = models.JSONField(blank=True, default=dict)

    class Meta:
        # so the model shows up in the admin / docs as "profile"
        verbose_name = "user profile"
        verbose_name_plural = "user profiles"

    def as_dict(self):
        return {"avatar": self.avatar}

    def __str__(self):
        return f"profile:{self.user_id}"


class Team(models.Model):
    """A saved competitive team: up to six Pokémon. `members` is a list of up
    to six entries (null for an empty slot); each entry is a small dict the
    front end sends (at minimum a `name`, the PokeAPI slug of a Pokémon). The
    team's overall type coverage is computed on the fly by the
    `/api/team-coverage/` endpoint from the members' types, so it is not
    stored here."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="teams",
    )
    name = models.CharField(max_length=64, default="My team")
    members = models.JSONField(default=list)
    # The game the team is for (a team-builder game key, "" = All games).
    game = models.CharField(max_length=64, blank=True, default="")
    # The share code of this team's Community Teams post ("" = none). Set when
    # the team is posted to the Community tab; the builder uses it to update
    # (not re-post) the same entry and to remove it — a team is posted once.
    community_code = models.CharField(max_length=16, blank=True, default="")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created", "id"]

    def as_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "members": self.members,
            "game": self.game,
            "community_code": self.community_code,
            "created": self.created.isoformat(),
            "updated": self.updated.isoformat(),
        }

    def __str__(self):
        return f"{self.user_id}:{self.name}"


class SharedTeam(models.Model):
    """A frozen copy of a team, addressed by a short share code so anyone who
    has the link can view it without logging in. The team is copied (not
    referenced) so it stays put even if the owner later edits or deletes the
    original. `user` records who shared it, so the owner can unshare it;
    `owner_name` is a display copy for anonymous viewers."""

    code = models.CharField(max_length=16, unique=True, db_index=True)
    name = models.CharField(max_length=64, default="Shared team")
    members = models.JSONField(default=list)
    # The game the team was made for (a team-builder game key, e.g.
    # "scarlet-violet"); the empty string is "All games". Shown on the
    # Community Teams cards and used by the sort-by-game filter.
    game = models.CharField(max_length=64, blank=True, default="")
    # True when the team was posted to the Community Teams tab (as opposed to a
    # plain share link, which stays community=False). The Community Teams page
    # lists only community=True teams.
    community = models.BooleanField(default=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="shared_teams",
        null=True,
        blank=True,
    )
    owner_name = models.CharField(max_length=64, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    def as_dict(self):
        return {
            "code": self.code,
            "name": self.name,
            "members": self.members,
            "game": self.game,
            "community": self.community,
            "owner_name": self.owner_name,
            "created": self.created.isoformat(),
        }

    def __str__(self):
        return f"shared:{self.code}"


class TeamRating(models.Model):
    """A user's 1–5 star rating of a shared team. One rating per
    (user, shared_team); the shared page shows the average of them."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="team_ratings",
    )
    shared_team = models.ForeignKey(
        SharedTeam,
        on_delete=models.CASCADE,
        related_name="ratings",
    )
    stars = models.PositiveSmallIntegerField()

    class Meta:
        unique_together = [("user", "shared_team")]
        ordering = ["id"]

    def __str__(self):
        return f"{self.user_id}→{self.shared_team_id}:{self.stars}★"


class JsonDoc(models.Model):
    """What used to live in the data/*.json files: one named JSON document
    per row (``pokemon_list.json``, ``move_meta.json``, ...). The read-only
    seed that ships with the code is data/reference.sqlite3 (see store.py);
    rows here are what the running site has written on top of it."""

    name = models.CharField(max_length=128, unique=True)
    data = models.JSONField()
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class PokeApiCache(models.Model):
    """One cached PokeAPI response (replaces data/pokeapi_cache/<md5>.json).
    `key` is the md5 of the URL."""

    key = models.CharField(max_length=32, primary_key=True)
    data = models.JSONField()

    def __str__(self):
        return self.key
