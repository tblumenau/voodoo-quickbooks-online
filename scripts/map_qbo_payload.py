#!/usr/bin/env python3
"""Preview a saved QBO entity through the normal ``voodoo-qbo map`` command.

This compatibility helper adds the repository to Python's import path and then
delegates to the documented CLI.  Mapping is local and does not contact QBO or
Voodoo, making it a safe first tool while adapting YAML and CSV files.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voodoo_quickbooks_online.cli import main


def _cli_arguments(arguments: list[str]) -> list[str]:
    """Place the wrapper's optional environment file before the hidden command.

    ``--env-file`` belongs to the top-level ``voodoo-qbo`` parser, while this
    convenience script supplies ``map`` on the reader's behalf.  Accepting the
    option in the wrapper's natural position keeps documented commands such as
    ``map_qbo_payload.py --env-file .env ...`` both readable and equivalent to
    ``voodoo-qbo --env-file .env map ...``.
    """

    map_arguments = list(arguments)
    environment_arguments: list[str] = []
    for index, argument in enumerate(map_arguments):
        if argument == "--env-file":
            if index + 1 >= len(map_arguments):
                # Let argparse produce its normal focused "expected one argument"
                # message after the option is moved to the top-level parser.
                environment_arguments = [argument]
                del map_arguments[index]
            else:
                environment_arguments = map_arguments[index : index + 2]
                del map_arguments[index : index + 2]
            break
        if argument.startswith("--env-file="):
            environment_arguments = [argument]
            del map_arguments[index]
            break
    return [*environment_arguments, "map", *map_arguments]


# Reusing the CLI parser keeps all mapping options and validation identical to
# the installed command while _cli_arguments handles the one hidden-subcommand
# ordering detail described above.
raise SystemExit(main(_cli_arguments(sys.argv[1:])))
