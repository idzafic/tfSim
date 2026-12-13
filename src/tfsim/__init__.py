"""tfSim (Transient Fault Simulation): fault transient simulator for two terminal three phase lines."""
__version__ = "0.2.0"


def __getattr__(name):
    if name in ("Simulator", "Result", "default_config"):
        from . import api
        return getattr(api, name)
    raise AttributeError(name)
