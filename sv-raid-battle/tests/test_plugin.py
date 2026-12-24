"""The plugin loads into pokeldn and serves a battle it builds."""
import json
import os
from pathlib import Path

import pytest

from conftest import POKELDN, HERE


@pytest.fixture
def plugins(monkeypatch):
    if not os.path.isdir(os.path.join(POKELDN, "pokeldn")):
        pytest.skip("needs a pokeldn checkout")
    monkeypatch.syspath_prepend(POKELDN)
    from pokeldn import plugins
    monkeypatch.setenv("POKELDN_PLUGINS", os.path.dirname(HERE))
    monkeypatch.setattr(plugins, "_guard", lambda wanted: None)
    plugins._reset()
    yield plugins
    plugins._reset()


def test_pokeldn_finds_the_battle_server(plugins):
    from pokeldn.sv import raid_battle
    server = plugins.battle_server("sv", "clean")
    assert server is not None and server.plugin == "sv-raid-battle"
    case = json.loads((Path(__file__).parent / "data" / "battles.json").read_text())[0]
    battle = raid_battle.RaidBattle(server.factory, bytes.fromhex(case["bootstrap"]),
                                    partners=[bytes.fromhex(p) for p in case["partners"]])
    battle.start(0.0)
    assert battle.poll(0.1)


def test_the_app_s_tool_runs_the_raid_host_with_the_server(plugins, monkeypatch):
    from pokeldn.app import command
    from pokeldn.app.settings import Settings
    plugins.load()
    tools = {t.key: t for g in plugins.games() if g.key == "sv" for t in g.tools}
    tool, host = tools["sv-raid-battle"], tools["sv-raid-host"]
    assert not {f.key for f in tool.fields} & {"--raid-players"} and command.raid_consoles(tool, {}) == 1
    args, players = (command.build(t, {}, {}, Settings(capture=False), "now") for t in (tool, host))
    at = players.index("--raid-players")
    assert args == players[:at] + players[at + 2:]
    ran = []
    monkeypatch.setattr(plugins, "run_launcher", lambda script, argv: ran.append((script, argv)) or 0)
    import importlib.util
    spec = importlib.util.spec_from_file_location("raid_tool", tool.script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--channel", "1"]) == 0
    assert ran == [("bin/sv_host.py", ["--channel", "1", "--raid-serve", "clean"])]
