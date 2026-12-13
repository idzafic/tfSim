"""Command line entry point: tfsim <command> [options]. Each command forwards to the module of the same task."""
import sys

from . import __version__

COMMANDS = {
    "run": ("tfsim.run_cli", "Run one scenario from a version 2 XML file (fault, switches and trips on the command line)"),
    "simulate": ("tfsim.simulator", "Run one fault simulation and write COMTRADE files"),
    "experiment": ("tfsim.experiment", "Comparison experiment with PDE, Bergeron reference and optional Simulink"),
    "dataset": ("tfsim.dataset", "Generate a labelled dataset of fault records"),
    "validate": ("tfsim.validation", "Independent numerical checks"),
    "scenario": ("tfsim.network", "Scenario simulation with generators, loads, transformers, pi equivalents and switch schedule"),
    "import-csv": ("tfsim.importers", "Compare an external (Simulink or EMTP) CSV with the PDE solver"),
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(f"tfsim {__version__}\nusage: tfsim <command> [options]\n")
        for k, (_, d) in COMMANDS.items():
            print(f"  {k:11s} {d}")
        return 0
    if argv[0] == "--version":
        print(__version__)
        return 0
    if argv[0] not in COMMANDS:
        print(f"unknown command {argv[0]}", file=sys.stderr)
        return 2
    import importlib
    mod = importlib.import_module(COMMANDS[argv[0]][0])
    sys.argv = [f"tfsim {argv[0]}"] + argv[1:]
    mod.main(argv[1:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
