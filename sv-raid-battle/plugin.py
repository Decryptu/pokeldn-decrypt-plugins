"""pokeldn plugin: serves a Scarlet / Violet Tera Raid battle from the host, as a tool of the app and as `--raid-serve clean`."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from raidbattle.server import Server  # noqa: E402


def tool():
    """The app's Tera Raid host with a battle that is fought to its end: its fields and flags, for one console."""
    from dataclasses import replace
    from pokeldn.app import catalog
    host = next(t for t in catalog.SV.tools if t.key == "sv-raid-host")
    choose, start, search, *_ = host.steps
    return replace(
        host, key="sv-raid-battle", name="Tera Raid (served battle)", script="raid.py",
        summary="Host a Tera Raid for one console and play the whole battle with it: our server runs the fight.",
        steps=(choose, start, search,
               "Press Ready on the console: the raid starts once it is in and Ready, or when the lobby timer runs out.",
               "Fight on as usual. Keep pokeldn running until the raid is over: the battle runs here.",
               host.steps[-1]),
        fields=tuple(f for f in host.fields if f.key != "--raid-players"), doc="", activity="", variant=())


def register(api):
    api.add_battle_server("sv", "clean", Server, "Tera Raid battle (clean room)")
    api.add_tool("sv", tool())
