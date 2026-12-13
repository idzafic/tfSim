# Examples

| Folder | Content |
|---|---|
| [demos](demos) | Ten demonstration networks. Each one shows one phenomenon. The COMTRADE records and a plot of every run are included. |
| [FLOC](FLOC) | Configurations and scripts of a data set of 1183 fault records for testing fault locators: 39 network configurations and one script per record. The COMTRADE files are in [tfSim-COMTRADE](https://github.com/idzafic/tfSim-COMTRADE). |

Both folders need only tfSim. It is installed from the wheel:

```bash
pip install https://github.com/idzafic/tfSim/raw/main/wheels/tfsim-0.2.0-py3-none-any.whl
```

Or the sources are used directly:

```bash
PYTHONPATH=../src python demos/run_demos.py      # Windows: set PYTHONPATH=..\src
```

Every network file of both folders is also opened in the desktop application.
