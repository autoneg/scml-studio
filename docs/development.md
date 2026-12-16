# Development

```bash
git clone https://github.com/autoneg/scml-studio
cd scml-studio
uv sync
uv run pytest
uv run scml-studio --no-browser
```

`uv sync` takes scml from its GitHub master branch. GitHub Actions runs all tests on Windows,
macOS and Linux.

The browser side is plain JavaScript in `src/scml_studio/static`, with no build step: edit and
reload.

## These docs

```bash
uvx --with mkdocs-material mkdocs serve
```

They are published when `main` changes. `scripts/record_gifs.py` records the animations again.

## Release

Set the version in `pyproject.toml`, then push a tag with the same version:

```bash
git tag v0.1.0
git push origin v0.1.0
```

GitHub Actions tests it, builds it and publishes it to PyPI.

## Good to know

- Saved specs without a year mean SCML 2024, so old runs and links keep working.
- `scml_studio/patches.py` fixes a negmas problem with loading checkpoints, until negmas has it.
- scml's `Placeholder` and `StdPlaceholder` are not offered as agents: they stand for an agent to be
  replaced and raise an error when played.
