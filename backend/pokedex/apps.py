import threading

from django.apps import AppConfig


class PokedexConfig(AppConfig):
    name = 'pokedex'

    def ready(self):
        # Warm the network-availability probe in the background, so the first
        # real request never blocks on it. If PokeAPI is unreachable the probe
        # takes up to 3s (a connection timeout); running it on worker startup
        # means that cost is paid before any user is served, and every page
        # load then answers from the committed seeds in milliseconds.
        # When PokeAPI is reachable the probe succeeds in a fraction of a second.
        # A daemon thread: it dies with the worker and never blocks shutdown.
        def _warm():
            try:
                from . import api
                api._network_available()
            except Exception:
                pass
        threading.Thread(target=_warm, daemon=True).start()
