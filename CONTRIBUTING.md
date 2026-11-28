# Contributing to prOwl

Use Python 3.12 or later. Create a virtual environment, install the dependencies, and run the tests before opening a PR.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

Run `python -m prowl sandbox` with Docker available to exercise the container tests. Run `python -m prowl eval --offline` to check detection, review, CI repair, and issue triage without model credentials. For a change to the review flow, include the affected path, the behavior change, and the verification command in your PR.

Use a disposable repository for end-to-end testing. Keep `.env`, private code, and sensitive runtime artifacts out of commits. For a security report, contact a maintainer privately and include the affected revision plus a redacted description of the behavior.

Contributions follow the repository's [MIT license](LICENSE).
