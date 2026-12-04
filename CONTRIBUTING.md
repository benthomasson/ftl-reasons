# Contributing to ftl-reasons

Thanks for your interest in contributing! This document explains how to get
started.

## Setting up

```bash
git clone https://github.com/benthomasson/ftl-reasons.git
cd ftl-reasons
python -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

## Running tests

```bash
pytest
```

Tests live in `tests/`. The project uses pytest with no additional plugins
beyond pytest-cov.

## Submitting changes

1. Fork the repository and create a branch from `main`.
2. Add tests for any new behaviour or bug fix.
3. Make sure the full test suite passes (`pytest`).
4. Open a pull request against `main` with a clear description of what changed
   and why.

Keep pull requests focused — one logical change per PR is easier to review
than a bundle.

## Reporting bugs

Open an issue on GitHub. A minimal reproduction (a short command sequence or
test case) is the single most helpful thing you can include.

## Code of Conduct

This project follows the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md).
By participating you agree to abide by its terms.
