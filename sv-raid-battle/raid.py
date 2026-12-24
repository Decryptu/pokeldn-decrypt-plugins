#!/usr/bin/env python3
"""The app's tool: pokeldn's Scarlet / Violet raid host with this plugin's server behind the battle. It takes the host's
own options."""
import sys

HOST = "bin/sv_host.py"
SERVER = "clean"


def build_parser():
    from pokeldn.app.introspect import parser_of
    return parser_of(HOST)


def main(argv=None):
    from pokeldn.plugins import run_launcher
    argv = list(sys.argv[1:] if argv is None else argv)
    if {"-h", "--help"} & set(argv):
        build_parser().print_help()
        return 0
    return run_launcher(HOST, [*argv, "--raid-serve", SERVER])


if __name__ == "__main__":
    sys.exit(main())
