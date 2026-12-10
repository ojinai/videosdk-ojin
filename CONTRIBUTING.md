# Contributing

## Releasing

Releases go to PyPI by Trusted Publishing (no tokens) through `.github/workflows/release.yml`. Bump
`__version__` in `src/videosdk/plugins/ojin/version.py` and merge to `main`: the workflow checks that the version
changed, runs ruff and the offline tests, builds, publishes to PyPI (GitHub Environment `pypi`) and tags `vX.Y.Z`.
It can also be run by hand (workflow_dispatch) to publish the version currently on `main`.
One-time setup: a pending trusted publisher on PyPI (owner `ojinai`, repo `videosdk-plugins-ojin`, workflow
`release.yml`, environment `pypi`) and a GitHub Environment named `pypi`.

## Development

```bash
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
```

Headless smoke test (needs real keys; starts paid sessions): start `examples/agent.py` and serve `examples/` as in the
README Quickstart, open `viewer.html?token=...&meetingId=...` in headless Chromium started with
`--use-fake-device-for-media-stream --use-fake-ui-for-media-stream --autoplay-policy=no-user-gesture-required`, press
Join, and expect the viewer log line `agent video <width>x<height>` (the first avatar frame) and, in `agent.log`,
`agent output speech: Hi! I'm an Ojin avatar`. Then stop both processes.
