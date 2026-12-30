import argparse
from importlib import import_module


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="terminder",
        description="Terminal to-do list with assignment reminders.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("remind", help="Print assignments due in the next 7 days.")

    command = parser.parse_args(argv).command or "tui"
    import_module(f".{command}", __name__).main()
    return 0
