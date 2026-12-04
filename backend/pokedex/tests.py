"""Tests for the PokéSearcher backend.

Three layers, run by `python manage.py test` (and by the CI workflow on
every pull request):

* unit tests for the pure name/label helpers in `api.py`,
* API contract tests for the JSON endpoints, with the network calls
  mocked out so the suite is fast and needs no internet access, and
* the account + favourites flow end to end against the real database
  (the Django test runner gives every test an isolated test database).
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from . import api, views
from .models import Favourite, SharedTeam, Team, TeamRating
from .views import _username_is_offensive


# ---------------------------------------------------------------------------
# Unit tests: pure helpers (no database, no network).
# ---------------------------------------------------------------------------

class SlugTests(TestCase):
    def test_spaces_and_underscores_become_hyphens(self):
        self.assertEqual(api._ability_slug("Power Construct"), "power-construct")
        self.assertEqual(api._ability_slug("power_construct"), "power-construct")

    def test_apostrophes_are_dropped(self):
        self.assertEqual(api._ability_slug("Pikachu's Pickup"), "pikachus-pickup")

    def test_accents_are_stripped(self):
        # "Poké Ball" -> "poke-ball" (the combining accent is removed).
        self.assertEqual(api._ability_slug("Poké Ball"), "poke-ball")

    def test_multiple_spaces_collapse(self):
        self.assertEqual(api._ability_slug("  Iron   Fist  "), "iron-fist")

    def test_empty_and_none(self):
        self.assertEqual(api._ability_slug(""), "")
        self.assertEqual(api._ability_slug(None), "")


class UsernameScreenTests(TestCase):
    def test_clean_names_pass(self):
        for name in ["pika", "AshKetchum", "Red", "blue", "Bulbasaur1",
                     "Gary", "misty", "ProfOak", "teamrocket", "sergeant"]:
            self.assertFalse(_username_is_offensive(name), name)

    def test_obvious_swears_are_blocked(self):
        for name in ["fuck", "shitty", "cuntface", "dickhead", "slutty",
                     "whore", "bastard", "prick"]:
            self.assertTrue(_username_is_offensive(name), name)

    def test_punctuation_and_case_do_not_evade(self):
        # "F-U-C-K" and "F***" both reduce to the banned word.
        self.assertTrue(_username_is_offensive("F-U-C-K"))
        self.assertTrue(_username_is_offensive("F***"))
        self.assertTrue(_username_is_offensive("Sh!t"))

    def test_containing_a_banned_substring_is_blocked(self):
        self.assertTrue(_username_is_offensive("fuckyou"))
        self.assertTrue(_username_is_offensive("ashitname"))
        self.assertTrue(_username_is_offensive("dicks123"))

    def test_stretched_spaced_and_symbol_evasions_are_blocked(self):
        for name in ["fuuuck", "f u c k", "$h1t", "sh1t", "f_u_c_k"]:
            self.assertTrue(_username_is_offensive(name), name)

    def test_other_languages_are_blocked(self):
        for name in ["scheiße", "merde", "puta", "пизда", "блядь", "くそ",
                     "死ね", "操你妈", "씨발", "madarchod", "kurwa", "ѕhit",
                     "ｆｕｃｋ", "fu\u200bck", "ПИЗДА"]:
            self.assertTrue(_username_is_offensive(name), name)

    def test_international_and_game_names_pass(self):
        for name in ["ピカチュウ", "皮卡丘", "피카츄", "Пикачу", "Éclair",
                     "Müller", "Niño", "Tyranitar", "Inferno", "Peter", "Bob", "Regina", "Spicy"]:
            self.assertFalse(_username_is_offensive(name), name)

    def test_normal_nicknames_pass(self):
        for name in ["Sparky", "Mr. Zap", "Leafy", "Tank", "Pika Pal", "Bubbles"]:
            self.assertFalse(_username_is_offensive(name), name)

    def test_team_and_nickname_are_filtered(self):
        from django.contrib.auth.models import User
        User.objects.create_user("trainer", password="pw12345")
        self.client.login(username="trainer", password="pw12345")
        bad_nick = {"name": "My team", "members": [
            {"name": "pikachu", "nickname": "f u c k"}]}
        r = self.client.post("/api/teams/", bad_nick, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("nickname", r.json()["errors"])
        bad_name = {"name": "shitteam", "members": [{"name": "pikachu"}]}
        r = self.client.post("/api/teams/", bad_name, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("name", r.json()["errors"])
        ok = {"name": "Good team", "members": [
            {"name": "pikachu", "nickname": "Sparky"}]}
        r = self.client.post("/api/teams/", ok, content_type="application/json")
        self.assertEqual(r.status_code, 201)

    def test_registration_rejects_a_banned_name(self):
        response = self.client.post(
            "/api/register/",
            {"username": "bigbastard", "password": "secret123"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json()["errors"])


class DisplayLabelTests(TestCase):
    def test_minior_meteor_form(self):
        self.assertEqual(
            api._display_label("minior-red-meteor", "minior"), "Meteor")

    def test_minior_core_forms(self):
        self.assertEqual(
            api._display_label("minior-red", "minior"), "Red Core")
        self.assertEqual(
            api._display_label("minior-blue", "minior"), "Blue Core")

    def test_non_minior_form_keeps_its_label(self):
        # A regular form gets its normal label, with no " Core" suffix.
        self.assertNotIn(
            "Core", api._display_label("necrozma-ultra", "necrozma"))


class NormalizedVersionGroupTests(TestCase):
    def test_unknown_names_pass_through(self):
        # A version group with no known alias is returned unchanged.
        self.assertEqual(api._norm_vg("some-unknown-game"), "some-unknown-game")


class DexNumberTests(TestCase):
    # Regression: the cached pokemon list stores `id` as a *string*, and a
    # str < int compare raised and 503'd the whole /pokemon-list/ (which also
    # feeds the team-builder sprites). The id must be coerced to int first.
    def test_string_id_below_10000_is_the_dex_number(self):
        self.assertEqual(api._dex_number("pikachu", "25", {}), 25)

    def test_string_id_above_10000_falls_back_to_species(self):
        # A Mega has its own id (>= 10000) -> take the species' Dex number.
        self.assertEqual(
            api._dex_number("charizard-mega-x", "10034",
                            {"charizard": 6}), 6)

    def test_int_id_still_works(self):
        self.assertEqual(api._dex_number("pikachu", 25, {}), 25)


class EvolutionTreeGameTests(TestCase):
    """Regression for the greyed-out bug: a node of the evolution tree is
    greyed out when the selected game is not in its `games` list. That list
    used to come only from PokeAPI's Pokedex list, which omits Alola / Hoenn
    for many Gen-6 Pokémon (Froakie / Frogadier / Greninja) — so those were
    greyed out in Sun / Moon even though the detail page listed them. The tree
    now sources the games from the same place the detail page does."""

    def _node_by_form(self, tree, form):
        def walk(node):
            if node.get("form") == form:
                return node
            for b in node.get("branches") or []:
                hit = walk(b["node"])
                if hit:
                    return hit
        return walk(tree)

    def test_froakie_line_nodes_include_sun_and_moon(self):
        # The Froakie -> Frogadier -> Greninja line, on the Froakie page.
        chain = api._fetch_chain(api._fetch_species("froakie"))
        tree = api._evolution_tree(chain, "froakie", "froakie")
        for form in ("froakie", "frogadier", "greninja"):
            node = self._node_by_form(tree, form)
            self.assertIsNotNone(node, "no %s node in the line" % form)
            for game in ("sun-moon", "ultra-sun-ultra-moon"):
                self.assertIn(
                    game, node["games"],
                    "%s should not be greyed out in %s" % (form, game))

    def test_greninja_node_carries_ash_form_not_only_mega(self):
        # On the Froakie / Frogadier pages the Greninja node of the line must
        # show the Ash-Greninja form change, not only its Mega Evolution.
        for page in ("froakie", "frogadier"):
            chain = api._fetch_chain(api._fetch_species("froakie"))
            tree = api._evolution_tree(chain, page, page)
            node = self._node_by_form(tree, "greninja")
            self.assertIsNotNone(node, "no greninja node on the %s page" % page)
            forms = [b["node"]["form"] for b in node.get("branches") or []]
            self.assertIn("greninja-ash", forms)
            self.assertIn("greninja-mega", forms)

    def test_pure_form_tree_is_flagged_for_the_forms_title(self):
        # A form-change species with no evolution line (Hoopa) builds a form
        # tree the Details tab must title "Forms", not "Evolution".
        detail = api.fetch_pokemon("hoopa")
        self.assertTrue(detail.get("form_tree"))
        self.assertIsNotNone(detail.get("evolution_tree"))


# ---------------------------------------------------------------------------
# API contract tests (network calls mocked out).
# ---------------------------------------------------------------------------

class CsrfEndpointTests(TestCase):
    def test_get_mints_the_csrf_cookie(self):
        # The SPA calls this once on load to get the token it later sends back
        # as X-CSRFToken on the state-changing requests.
        response = self.client.get("/api/csrf/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        self.assertIn("csrftoken", self.client.cookies)


class MeEndpointTests(TestCase):
    def test_anonymous_is_401(self):
        response = self.client.get("/api/me/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"is_authenticated": False})

    def test_authenticated_returns_username(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.get("/api/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"is_authenticated": True, "username": "alice",
             "email": "", "avatar": ""})

    def test_set_avatar(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        avatar = "data:image/png;base64,QUJD"
        response = self.client.post(
            "/api/me/avatar/", {"avatar": avatar},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "avatar": avatar})
        # the /me/ endpoint now reports it
        self.assertEqual(
            self.client.get("/api/me/").json()["avatar"], avatar)

    def test_set_avatar_large_is_served_separately(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        small, large = "data:image/png;base64,QUJD", "data:image/png;base64,QUJDRA=="
        self.client.post(
            "/api/me/avatar/", {"avatar": small, "avatar_large": large},
            content_type="application/json")
        self.assertEqual(self.client.get("/api/me/").json()["avatar"], small)
        self.assertEqual(
            self.client.get("/api/me/avatar/").json()["avatar"], large)

    def test_set_avatar_rejects_non_data_url(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/avatar/", {"avatar": "http://evil.example/x.png"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_remove_avatar(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        self.client.post(
            "/api/me/avatar/", {"avatar": "data:image/png;base64,QUJD"},
            content_type="application/json")
        response = self.client.delete("/api/me/avatar/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/me/").json()["avatar"], "")

    def test_rename_username(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/username/", {"username": "bob"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"username": "bob"})
        user.refresh_from_db()
        self.assertEqual(user.username, "bob")
        # /me/ reflects the new name
        self.assertEqual(
            self.client.get("/api/me/").json()["username"], "bob")

    def test_rename_to_taken_name_is_rejected(self):
        User.objects.create_user("taken", password="secret123")
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/username/", {"username": "taken"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json()["errors"])
        # the original name is untouched
        user.refresh_from_db()
        self.assertEqual(user.username, "alice")

    def test_rename_to_offensive_name_is_rejected(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/username/", {"username": "bigbastard"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json()["errors"])
        user.refresh_from_db()
        self.assertEqual(user.username, "alice")

    def test_rename_requires_login(self):
        response = self.client.post(
            "/api/me/username/", {"username": "bob"},
            content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_avatar_requires_login(self):
        response = self.client.post(
            "/api/me/avatar/", {"avatar": "data:image/png;base64,QUJD"},
            content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_set_email(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/email/", {"email": "alice@example.com"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.email, "alice@example.com")
        self.assertEqual(
            self.client.get("/api/me/").json()["email"], "alice@example.com")

    def test_set_blank_email_clears_it(self):
        user = User.objects.create_user("alice", "alice@example.com",
                                        password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/email/", {"email": ""},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.email, "")

    def test_email_rejects_an_invalid_address(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/email/", {"email": "not-an-email"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json()["errors"])

    def test_email_already_used_by_another_account_is_rejected(self):
        User.objects.create_user("bob", "Shared@Example.com",
                                 password="secret123")
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/email/", {"email": "shared@example.com"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json()["errors"])
        user.refresh_from_db()
        self.assertEqual(user.email, "")

    def test_user_can_re_set_their_own_email(self):
        user = User.objects.create_user("alice", "alice@example.com",
                                        password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/email/", {"email": "ALICE@example.com"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

    def test_register_rejects_an_email_already_in_use(self):
        User.objects.create_user("bob", "shared@example.com",
                                 password="secret123")
        response = self.client.post(
            "/api/register/",
            {"username": "carol", "password": "Secret123!",
             "email": "SHARED@example.com"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json()["errors"])
        self.assertFalse(User.objects.filter(username="carol").exists())

    # ---- last search (the "last search" feature, §30) ----

    def test_last_search_anonymous_get_is_empty(self):
        # A GET is open to anyone; with no login there is nothing stored.
        response = self.client.get("/api/me/last-search/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"kind": "", "name": "", "searches": {}})

    def test_last_search_anonymous_post_is_rejected(self):
        # Recording needs a login — anonymous visitors keep theirs in the
        # browser's sessionStorage instead.
        response = self.client.post(
            "/api/me/last-search/",
            {"kind": "pokemon", "name": "pikachu"},
            content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_last_search_set_and_get(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/last-search/",
            {"kind": "move", "name": "thunderbolt"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        expected = {"kind": "move", "name": "thunderbolt",
                    "searches": {"move": "thunderbolt"}}
        self.assertEqual(response.json(), expected)
        # A fresh GET returns what was stored.
        response = self.client.get("/api/me/last-search/")
        self.assertEqual(response.json(), expected)

    def test_last_search_is_kept_per_tab(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        self.client.post(
            "/api/me/last-search/",
            {"kind": "ability", "name": "levitate"},
            content_type="application/json")
        self.client.post(
            "/api/me/last-search/",
            {"kind": "pokemon", "name": "mew"},
            content_type="application/json")
        # The latest search is the headline one, but each tab keeps its own.
        response = self.client.get("/api/me/last-search/")
        self.assertEqual(response.json(), {
            "kind": "pokemon", "name": "mew",
            "searches": {"ability": "levitate", "pokemon": "mew"}})

    def test_last_search_truncates_overlong_values(self):
        # A hostile client can't stuff the column past its cap.
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        self.client.post(
            "/api/me/last-search/",
            {"kind": "x" * 100, "name": "y" * 200},
            content_type="application/json")
        profile = user.profile
        self.assertEqual(len(profile.last_search_kind), 32)
        self.assertEqual(len(profile.last_search_name), 128)

    def test_change_password(self):
        user = User.objects.create_user("alice", password="oldpass1!")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/password/",
            {"current": "oldpass1!", "new": "newpass1!"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("newpass1!"))
        self.assertFalse(user.check_password("oldpass1!"))

    def test_change_password_requires_the_current_one(self):
        user = User.objects.create_user("alice", password="oldpass1!")
        self.client.force_login(user)
        response = self.client.post(
            "/api/me/password/",
            {"current": "wrongpass1!", "new": "newpass1!"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("current", response.json()["errors"])
        user.refresh_from_db()
        self.assertTrue(user.check_password("oldpass1!"))

    def test_change_password_enforces_strength(self):
        user = User.objects.create_user("alice", password="oldpass1!")
        self.client.force_login(user)
        # "all letters" has no number and no symbol → rejected.
        response = self.client.post(
            "/api/me/password/",
            {"current": "oldpass1!", "new": "allletters"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("new", response.json()["errors"])

    def test_rename_updates_community_team_owner_name(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        # A community post records a frozen copy of the owner's name.
        SharedTeam.objects.create(
            code="ABC123", name="my team", members=[], community=True,
            user=user, owner_name="alice")
        response = self.client.post(
            "/api/me/username/", {"username": "bob"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        shared = SharedTeam.objects.get(code="ABC123")
        self.assertEqual(shared.owner_name, "bob")

    def test_delete_account_removes_user_and_teams(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.force_login(user)
        team = Team.objects.create(user=user, name="my team", members=[])
        SharedTeam.objects.create(
            code="ABC123", name="post", members=[], community=True,
            user=user, owner_name="alice")
        Favourite.objects.create(
            user=user, kind="pokemon", item_id="abra", name="Abra")
        response = self.client.post("/api/me/delete/",
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(Team.objects.filter(pk=team.pk).exists())
        post = SharedTeam.objects.get(code="ABC123")
        self.assertEqual(post.owner_name, "Deleted User")
        self.assertIsNone(post.user)
        self.assertFalse(
            Favourite.objects.filter(user_id=user.pk).exists())


class FilterDataEndpointTests(TestCase):
    def test_unknown_kind_is_rejected(self):
        response = self.client.get("/api/filter-data/", {"kind": "nonsense"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "unknown kind"})


class PokemonEndpointContractTests(TestCase):
    def test_empty_query_is_200_with_empty_q(self):
        response = self.client.get("/api/pokemon/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"q": ""})

    def test_found_pokemon_includes_chart_and_version_groups(self):
        fake = {"id": "25", "name": "pikachu", "species": "pikachu",
                "types": ["electric"], "stats": [], "abilities": [],
                "games": [["red-blue", "Red / Blue"]]}
        with mock.patch.object(api, "fetch_pokemon", return_value=fake):
            response = self.client.get("/api/pokemon/", {"q": "pikachu"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["q"], "pikachu")
        self.assertEqual(body["pokemon"]["name"], "pikachu")
        self.assertIn("version_groups", body)
        self.assertIn("type_chart", body)

    def test_unknown_pokemon_is_not_found(self):
        with mock.patch.object(api, "fetch_pokemon", return_value=None):
            response = self.client.get("/api/pokemon/", {"q": "nope"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"q": "nope", "not_found": True})

    def test_lookup_failure_degrades_to_503(self):
        with mock.patch.object(
                api, "fetch_pokemon",
                side_effect=Exception("pokeapi is down")):
            response = self.client.get("/api/pokemon/", {"q": "pikachu"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "lookup failed"})


class ListEndpointContractTests(TestCase):
    def test_pokemon_list_returns_the_cached_list(self):
        fake = [{"id": "1", "name": "bulbasaur", "sprite": "x"},
                {"id": "2", "name": "ivysaur", "sprite": "y"}]
        with mock.patch("pokedex.views.get_pokemon_list", return_value=fake):
            response = self.client.get("/api/pokemon-list/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), fake)

    def test_pokemon_list_outage_is_503(self):
        with mock.patch(
                "pokedex.views.get_pokemon_list",
                side_effect=Exception("network down")):
            response = self.client.get("/api/pokemon-list/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"error": "pokemon list unavailable"})


class NatureEndpointTests(TestCase):
    def test_list_returns_all_25_natures(self):
        response = self.client.get("/api/nature-list/")
        self.assertEqual(response.status_code, 200)
        names = response.json()
        self.assertEqual(len(names), 25)
        self.assertIn("adamant", names)
        self.assertIn("hardy", names)

    def test_detail_by_slug(self):
        response = self.client.get("/api/nature/", {"q": "adamant"})
        self.assertEqual(response.status_code, 200)
        n = response.json()["nature"]
        self.assertEqual(n["label"], "Adamant")
        self.assertEqual(n["boost"], "Attack")
        self.assertEqual(n["decrease"], "Sp. Atk")

    def test_detail_is_case_insensitive(self):
        response = self.client.get("/api/nature/", {"q": "Timid"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["nature"]["name"], "timid")
        self.assertEqual(response.json()["nature"]["boost"], "Speed")

    def test_not_found(self):
        response = self.client.get("/api/nature/", {"q": "notarealnature"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json().get("not_found"))


# ---------------------------------------------------------------------------
# Account + favourites, end to end against the real database.
# ---------------------------------------------------------------------------

class RegisterEndpointTests(TestCase):
    def test_register_creates_a_logged_in_user(self):
        response = self.client.post(
            "/api/register/",
            {"username": "alice", "password": "P@ssw0rd1"},
            content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"username": "alice"})
        self.assertTrue(User.objects.filter(username="alice").exists())

    def test_duplicate_username_is_rejected(self):
        User.objects.create_user("alice", password="longenough")
        response = self.client.post(
            "/api/register/",
            {"username": "alice", "password": "longenough"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json()["errors"])

    def test_short_password_is_rejected(self):
        response = self.client.post(
            "/api/register/",
            {"username": "alice", "password": "short"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json()["errors"])

    def test_missing_username_is_rejected(self):
        response = self.client.post(
            "/api/register/",
            {"password": "longenough"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json()["errors"])


class LoginEndpointTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()   # failed-login counts must not leak between tests

    def test_valid_credentials_log_in(self):
        User.objects.create_user("bob", password="secret123")
        response = self.client.post(
            "/api/login/",
            {"username": "bob", "password": "secret123"},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"username": "bob"})

    def test_wrong_password_is_rejected(self):
        User.objects.create_user("bob", password="secret123")
        response = self.client.post(
            "/api/login/",
            {"username": "bob", "password": "wrong"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json()["errors"])

    def test_unknown_user_is_rejected(self):
        response = self.client.post(
            "/api/login/",
            {"username": "ghost", "password": "secret123"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)


class LoginRateLimitTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user("bob", password="secret123")
        self.addCleanup(cache.clear)

    def _login(self, password, username="bob"):
        return self.client.post(
            "/api/login/",
            {"username": username, "password": password},
            content_type="application/json")

    def test_locks_out_after_five_wrong_passwords(self):
        for _ in range(5):
            self.assertEqual(self._login("wrong").status_code, 400)
        # Now even the right password is refused.
        self.assertEqual(self._login("secret123").status_code, 429)

    def test_successful_login_resets_the_count(self):
        for _ in range(4):
            self._login("wrong")
        self.assertEqual(self._login("secret123").status_code, 200)
        for _ in range(4):
            self.assertEqual(self._login("wrong").status_code, 400)

    def test_unknown_usernames_are_limited_too(self):
        for _ in range(5):
            self._login("x", username="ghost")
        self.assertEqual(self._login("x", username="ghost").status_code, 429)

    def test_other_usernames_are_not_affected(self):
        User.objects.create_user("amy", password="secret123")
        for _ in range(5):
            self._login("wrong")
        self.assertEqual(self._login("secret123", username="amy").status_code, 200)


class LogoutEndpointTests(TestCase):
    def test_logout_returns_ok(self):
        user = User.objects.create_user("carol", password="secret123")
        self.client.force_login(user)
        response = self.client.post("/api/logout/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        # A fresh request is no longer authenticated.
        me = self.client.get("/api/me/")
        self.assertEqual(me.status_code, 401)


class FavouriteEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dave", password="secret123")
        self.client.force_login(self.user)

    def test_requires_authentication(self):
        self.client.logout()
        response = self.client.get("/api/favourites/")
        # SessionAuthentication answers an unauthenticated request to an
        # IsAuthenticated endpoint with 403 (not 401).
        self.assertEqual(response.status_code, 403)

    def test_add_list_and_delete_round_trip(self):
        # Add a favourite.
        add = self.client.post(
            "/api/favourites/",
            {"kind": "pokemon", "id": "pikachu", "name": "Pikachu",
             "sprite": "https://x/pikachu.png"},
            content_type="application/json")
        self.assertEqual(add.status_code, 201)
        fav_id = add.json()["id"]
        self.assertEqual(add.json()["item_id"], "pikachu")

        # It appears in the list.
        listing = self.client.get("/api/favourites/")
        self.assertEqual(listing.status_code, 200)
        ids = [f["item_id"] for f in listing.json()]
        self.assertEqual(ids, ["pikachu"])

        # Deleting it removes it.
        delete = self.client.delete(f"/api/favourites/{fav_id}/")
        self.assertEqual(delete.status_code, 200)
        self.assertEqual(delete.json(), {"ok": True})
        self.assertEqual(
            self.client.get("/api/favourites/").json(), [])

    def test_add_requires_id_and_name(self):
        response = self.client.post(
            "/api/favourites/",
            {"kind": "pokemon", "name": "no id here"},
            content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json()["errors"])

    def test_one_favourite_per_user_and_item(self):
        payload = {"kind": "move", "id": "thunderbolt", "name": "Thunderbolt"}
        self.client.post("/api/favourites/", payload,
                         content_type="application/json")
        self.client.post("/api/favourites/", payload,
                         content_type="application/json")
        # The unique constraint means the second POST returns the existing
        # row, not a duplicate.
        self.assertEqual(
            Favourite.objects.filter(user=self.user,
                                     item_id="thunderbolt").count(), 1)

    def test_users_cannot_see_each_others_favourites(self):
        other = User.objects.create_user("eve", password="secret123")
        Favourite.objects.create(user=other, kind="item",
                                 item_id="leftovers", name="Leftovers")
        listing = self.client.get("/api/favourites/")
        self.assertEqual(listing.json(), [])


# ---------------------------------------------------------------------------
# Teams (the Pokémon Team Builder), end to end against the real database.
# ---------------------------------------------------------------------------

class TeamEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dave", password="secret123")
        self.client.force_login(self.user)

    def test_requires_authentication(self):
        self.client.logout()
        response = self.client.get("/api/teams/")
        # SessionAuthentication answers an unauthenticated request to an
        # IsAuthenticated endpoint with 403 (not 401).
        self.assertEqual(response.status_code, 403)

    def test_create_list_update_delete_round_trip(self):
        # Create a team.
        add = self.client.post(
            "/api/teams/",
            {"name": "My team",
             "members": [{"name": "pikachu"}, {"name": "charizard"}, None]},
            content_type="application/json")
        self.assertEqual(add.status_code, 201)
        team_id = add.json()["id"]
        # Empty slots are kept as empty names, so the six-slot shape is
        # stable; a bare string member is normalised to a dict too.
        self.assertEqual(
            add.json()["members"],
            [{"name": "pikachu"}, {"name": "charizard"}, {"name": ""}])

        # It appears in the list.
        listing = self.client.get("/api/teams/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([t["name"] for t in listing.json()], ["My team"])

        # Updating it (PUT, as the front end sends) changes name and members.
        update = self.client.put(
            f"/api/teams/{team_id}/",
            {"name": "Better team",
             "members": [{"name": "gengar"}, {"name": "snorlax"}]},
            content_type="application/json")
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json()["name"], "Better team")
        self.assertEqual(
            update.json()["members"],
            [{"name": "gengar"}, {"name": "snorlax"}])

        # Deleting it removes it.
        delete = self.client.delete(f"/api/teams/{team_id}/")
        self.assertEqual(delete.status_code, 200)
        self.assertEqual(self.client.get("/api/teams/").json(), [])

    def test_more_than_six_members_are_truncated(self):
        response = self.client.post(
            "/api/teams/",
            {"name": "Big",
             "members": [{"name": f"p{i}"} for i in range(9)]},
            content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(response.json()["members"]), 6)

    def test_users_cannot_touch_each_others_teams(self):
        other = User.objects.create_user("eve", password="secret123")
        team = Team.objects.create(
            user=other, name="Eve's team",
            members=[{"name": "mewtwo"}, {"name": ""}] * 3)
        # Reading someone else's team is a 404, not a leak.
        self.assertEqual(self.client.get(f"/api/teams/{team.id}/").status_code, 404)
        self.assertEqual(
            self.client.delete(f"/api/teams/{team.id}/").status_code, 404)


class TeamCoverageEndpointTests(TestCase):
    def test_anonymous_can_compute_coverage(self):
        # The endpoint is open: the builder shows coverage live before the
        # user logs in to save.
        response = self.client.post(
            "/api/team-coverage/",
            {"members": [{"name": "pikachu"}, {"name": ""}]},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        # A lone Pikachu's team is weak to Ground.
        labels = {e["type"]: e["label"] for e in body["coverage"]}
        self.assertEqual(labels.get("ground"), "weak")
        # And it tells us the member's types so the UI can draw badges.
        self.assertEqual(body["types"].get("pikachu"), ["electric"])

    def test_unknown_names_are_just_not_there(self):
        response = self.client.post(
            "/api/team-coverage/",
            {"members": [{"name": "not-a-pokemon"}]},
            content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["coverage"], [])


class SharedTeamEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dave", password="secret123")
        self.other = User.objects.create_user("eve", password="secret123")
        self.client.force_login(self.user)

    def _make_team(self):
        return Team.objects.create(
            user=self.user, name="Sharing team",
            members=[{"name": "pikachu"}, {"name": "charizard"}])

    def test_share_returns_a_code_and_anyone_can_view_it(self):
        team = self._make_team()
        share = self.client.post(
            "/api/teams/share/", {"team_id": team.id},
            content_type="application/json")
        self.assertEqual(share.status_code, 201)
        code = share.json()["code"]
        self.assertTrue(len(code) >= 6)

        # A logged-out visitor can look the shared team up by code.
        self.client.logout()
        view = self.client.get(f"/api/team/share/{code}/")
        self.assertEqual(view.status_code, 200)
        body = view.json()
        self.assertEqual(body["name"], "Sharing team")
        self.assertEqual(body["owner_name"], "dave")
        self.assertEqual(
            [m["name"] for m in body["members"]], ["pikachu", "charizard"])
        self.assertIn("coverage", body)

    def test_cannot_share_someone_elses_team(self):
        other_team = Team.objects.create(
            user=self.other, name="Eve's", members=[{"name": "mewtwo"}])
        response = self.client.post(
            "/api/teams/share/", {"team_id": other_team.id},
            content_type="application/json")
        self.assertEqual(response.status_code, 404)

    def test_rate_requires_login_and_upserts(self):
        team = self._make_team()
        code = self.client.post(
            "/api/teams/share/", {"team_id": team.id},
            content_type="application/json").json()["code"]

        # A logged-out visitor can't rate.
        self.client.logout()
        self.assertEqual(
            self.client.post(f"/api/team/share/{code}/rate/",
                             {"stars": 5},
                             content_type="application/json").status_code,
            403)

        # Two ratings from Dave + one from Eve -> average (5+4+3)/3.
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(
            f"/api/team/share/{code}/rate/", {"stars": 5},
            content_type="application/json").status_code, 200)
        self.client.force_login(self.other)
        self.client.post(f"/api/team/share/{code}/rate/", {"stars": 3},
                         content_type="application/json")

        # Dave rates again: the first is overwritten, not duplicated.
        self.client.force_login(self.user)
        resp = self.client.post(f"/api/team/share/{code}/rate/", {"stars": 4},
                                content_type="application/json")
        body = resp.json()
        self.assertEqual(body["rating_count"], 2)  # Dave (now 4) + Eve (3)
        self.assertEqual(body["rating"], 3.5)
        self.assertEqual(body["my_rating"], 4)

        # The detail endpoint reports the average + the caller's own star.
        view = self.client.get(f"/api/team/share/{code}/").json()
        self.assertEqual(view["rating"], 3.5)
        self.assertEqual(view["rating_count"], 2)
        self.assertEqual(view["my_rating"], 4)

        # Out-of-range is rejected.
        self.assertEqual(self.client.post(
            f"/api/team/share/{code}/rate/", {"stars": 9},
            content_type="application/json").status_code, 400)

    def test_rate_zero_removes_the_rating(self):
        team = self._make_team()
        code = self.client.post(
            "/api/teams/share/", {"team_id": team.id},
            content_type="application/json").json()["code"]
        self.client.force_login(self.user)

        # A user rates, then clears it (stars: 0) -> back to no ratings.
        self.client.post(f"/api/team/share/{code}/rate/", {"stars": 5},
                         content_type="application/json")
        resp = self.client.post(f"/api/team/share/{code}/rate/", {"stars": 0},
                                content_type="application/json")
        body = resp.json()
        self.assertEqual(body["my_rating"], 0)
        self.assertIsNone(body["rating"])
        self.assertEqual(body["rating_count"], 0)
        self.assertEqual(TeamRating.objects.count(), 0)

        # 0 is a valid value (clearing), not rejected as out-of-range.
        self.assertEqual(resp.status_code, 200)

    def test_unknown_code_is_404(self):
        self.client.logout()
        response = self.client.get("/api/team/share/NOTAREALCODE/")
        self.assertEqual(response.status_code, 404)


class CommunityTeamsEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dave", password="secret123")
        self.other = User.objects.create_user("eve", password="secret123")
        self.client.force_login(self.user)

    def _post_community(self, **extra):
        body = {
            "name": "Posted team",
            "members": [{"name": "rayquaza-mega"}, {"name": "garchomp"}],
            "game": "scarlet-violet",
            "community": True,
        }
        body.update(extra)
        return self.client.post("/api/teams/share/", body,
                                content_type="application/json")

    def test_post_to_community_then_list_is_public(self):
        resp = self._post_community()
        self.assertEqual(resp.status_code, 201)
        code = resp.json()["code"]

        # A logged-out visitor can see it in the Community Teams list.
        self.client.logout()
        body = self.client.get("/api/community-teams/").json()
        self.assertEqual(len(body), 1)
        entry = body[0]
        self.assertEqual(entry["code"], code)
        self.assertEqual(entry["owner_name"], "dave")
        self.assertEqual(entry["game"], "scarlet-violet")
        self.assertIn("mega", entry["gimmicks"])
        self.assertEqual(entry["rating"], None)
        self.assertEqual(entry["rating_count"], 0)

    def test_plain_share_link_is_not_listed(self):
        # A share without community=True must not appear on the tab.
        resp = self.client.post(
            "/api/teams/share/",
            {"name": "Private link",
             "members": [{"name": "pikachu"}], "community": False},
            content_type="application/json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.client.get("/api/community-teams/").json(), [])

    def test_list_filters_by_game_gimmick_and_search(self):
        self._post_community()  # mega team, scarlet-violet
        # A tera team in a different game.
        self.client.post(
            "/api/teams/share/",
            {"name": "Tera team",
             "members": [{"name": "garchomp-tera"}],
             "game": "sword-shield", "community": True},
            content_type="application/json")
        self.assertEqual(len(self.client.get("/api/community-teams/").json()), 2)

        self.assertEqual(len(self.client.get(
            "/api/community-teams/?gimmick=mega").json()), 1)
        self.assertEqual(len(self.client.get(
            "/api/community-teams/?game=sword-shield").json()), 1)
        self.assertEqual(len(self.client.get(
            "/api/community-teams/?q=garchomp").json()), 2)
        self.assertEqual(len(self.client.get(
            "/api/community-teams/?q=nonexistentmon").json()), 0)

    def test_rating_is_averaged_and_sortable(self):
        code = self._post_community().json()["code"]
        TeamRating.objects.create(user=self.user, shared_team=SharedTeam.objects.get(code=code), stars=5)
        TeamRating.objects.create(user=self.other, shared_team=SharedTeam.objects.get(code=code), stars=4)
        body = self.client.get("/api/community-teams/").json()[0]
        self.assertEqual(body["rating"], 4.5)
        self.assertEqual(body["rating_count"], 2)
        self.assertEqual(body["my_rating"], 5)

    def test_no_team_to_share_is_400(self):
        self.assertEqual(self.client.post(
            "/api/teams/share/", {}, content_type="application/json"
        ).status_code, 400)


# §32: every free-text search/filter param is treated as data — capped in
# length, stripped of control characters, and answered with a clean 400 (not a
# 500 / an error page) when it is absurdly long.
class InputSanitisationTests(TestCase):
    def setUp(self):
        # a couple of the checks post a team, which needs a logged-in user
        self.user = User.objects.create_user("san", password="secret123")
        self.client.force_login(self.user)

    def test_clean_param_collapses_whitespace(self):
        self.assertEqual(views._clean_param("  a   b\t c  "), "a b c")

    def test_clean_param_drops_control_characters(self):
        self.assertEqual(views._clean_param("ab\x00cd\nef"), "abcdef")

    def test_clean_param_rejects_oversized(self):
        self.assertIsNone(views._clean_param("x" * 100))
        # a value exactly at the cap is fine
        self.assertEqual(views._clean_param("x" * 64), "x" * 64)

    def test_clean_name_list_caps_items_and_lengths(self):
        # the empty entry is dropped, and the 201-char item is capped to 64
        self.assertEqual(
            views._clean_name_list("a,bb,,c" + "d" * 200 + ",e"),
            ["a", "bb", "c" + "d" * 63, "e"])
        # empty / whitespace-only entries are dropped
        self.assertEqual(views._clean_name_list("a, ,b"), ["a", "b"])

    def test_form_moves_oversized_q_is_400(self):
        resp = self.client.get(
            "/api/form-moves/?q=" + "x" * 200)
        self.assertEqual(resp.status_code, 400)

    def test_community_teams_oversized_q_is_400(self):
        resp = self.client.get(
            "/api/community-teams/?q=" + "x" * 500)
        self.assertEqual(resp.status_code, 400)

    def test_community_teams_short_q_still_works(self):
        self.client.post("/api/teams/share/", {
            "name": "Test team",
            "members": [{"name": "garchomp"}],
            "game": "scarlet-violet",
            "community": True,
        }, content_type="application/json")
        resp = self.client.get("/api/community-teams/?q=test")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()), 1)

    def test_community_teams_bad_sort_falls_back(self):
        # an unknown sort value is ignored (treated as "newest"), not 500
        resp = self.client.get("/api/community-teams/?sort=;DROP%20TABLE")
        self.assertEqual(resp.status_code, 200)


class StoreTests(TestCase):
    """store.py: database documents layered over the read-only seed."""

    def test_seed_is_readable(self):
        from . import store
        self.assertTrue(store.seed_get("nature_list.json"))

    def test_database_row_wins_over_seed(self):
        from . import store
        seed = store.get("nature_list.json")
        self.assertTrue(store.put("nature_list.json", {"x": 1}))
        self.assertEqual(store.get("nature_list.json"), {"x": 1})
        self.assertNotEqual(seed, {"x": 1})
        self.assertLess(store.age("nature_list.json"), 5)

    def test_missing_document(self):
        from . import store
        self.assertIsNone(store.get("no_such_doc.json"))
        self.assertIsNone(store.age("no_such_doc.json"))

    def test_pokeapi_cache_roundtrip(self):
        from . import store
        url = "https://pokeapi.co/api/v2/pokemon/not-a-real-one"
        self.assertIsNone(store.cache_get(url))
        store.cache_put(url, {"id": 1})
        self.assertEqual(store.cache_get(url), {"id": 1})


class AutoDataTests(TestCase):
    def test_form_additions_merge_auto_doc(self):
        from unittest import mock
        from pokedex import api
        doc = {"tatsugiri-curly-mega": [["special-order", False, "Raises Sp. Atk."]]}
        with mock.patch.object(api, "_load_extra", return_value=doc):
            rows = api._form_additions("tatsugiri-curly-mega")
            self.assertEqual(rows[0][0], "special-order")
            ab = api._abilities_for({"name": "tatsugiri-curly-mega", "abilities": [
                {"ability": {"name": "special-order"}, "is_hidden": False}]})
        self.assertEqual([a["name"] for a in ab], ["special-order"])  # no duplicate

    def test_roman_and_games_endpoint(self):
        from pokedex import api
        self.assertEqual([api._roman(n) for n in (4, 9, 10, 11)], ["iv", "ix", "x", "xi"])
        r = self.client.get("/api/games/")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json(), list)
