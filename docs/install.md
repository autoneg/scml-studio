# Install

You need Python 3.11 or later, on Windows, macOS or Linux.

```bash
pip install scml-studio
scml-studio
```

Your browser opens on the library. Press Ctrl+C in the terminal to stop.

!!! note "If pip cannot find scml 0.10.0"
    scml-studio needs scml 0.10.0 or later, which has the final SCML 2027 rules. While it is
    not on PyPI, install scml from GitHub:

    ```bash
    pip install "scml @ git+https://github.com/yasserfarouk/scml.git" scml-studio
    ```

## The library

The first page lists your runs: worlds, tournaments and experiments you started here, and the
tournaments and logs scml itself saved in `~/negmas`. Open any other folder by its path.

## Where things are stored

Everything you run goes to `.scml-studio` in your home folder. Set the environment variable
`SCML_STUDIO_HOME` to use another place.

A world folder has the files scml itself writes (`stats`, `contracts` and `negotiations` as
Parquet, and `info.json`), plus `studio.json` and a `checkpoints` folder.

!!! warning "Keep it on your own computer"
    The server only answers your own computer (127.0.0.1). It runs agent code and loads saved
    Python objects, so do not open it to a network.
