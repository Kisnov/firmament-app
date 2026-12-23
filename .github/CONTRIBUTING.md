# Contributing

One person looks after Firmament, so the more concrete a proposal is, the sooner it can be read.

## A bug or an idea

Open an [issue](https://github.com/Kisnov/firmament-app/issues/new/choose) with its form. A security problem does not go in an
issue: see [`SECURITY.md`](SECURITY.md).

## Branches

- `dev` is the default branch: all work and every PR go there.
- `main` is always the last published version. It only moves when a version is published; do not open PRs to it.
- Name the branch after what it does: `feat/…`, `fix/…`, `docs/…` or `chore/…`.

## Commits and PRs

[Conventional Commits](https://www.conventionalcommits.org/) in one English line that says what changes for the person who
uses the app. The PR title has the same form (`feat:`, `fix:`, `docs:`…): it sets the label, it is the message of the
squashed commit, and it goes as it is into the notes of the version. One PR holds what belongs together; a rename goes alone.

Code, comments and docs are in short English; the interface is in Catalan. Python's standard library, plain ES modules and
WebGL2 only: no packages and no build.

## Before the PR

```
python -B -m unittest discover -s tests
node --test tests/web/*.mjs
```

The tests need FFmpeg, MKVToolNix and NumPy. `git config core.hooksPath .githooks` turns on a quick check before every push.
Try the app on made-up data: `python -m server.demo DIR`, then `python -m server --root DIR --port 8785`.
A change between `server/` and `web/` updates [`docs/api.md`](../docs/api.md) in the same PR.

## Review

The tests run on Linux and Windows on every PR. CodeRabbit, Codex and Qodo review the PRs to `dev`; every comment gets a fix or an answer.

## Publishing a version

Only the maintainer does it, by hand: Actions, "Publish a version", on `dev`. It builds the file of each system, tries it from nothing and runs
the tests with it; only then `main` moves to that commit and the release appears with the files and the titles of the PRs. With `trial` it
builds and tries everything and publishes nothing. A Mac can take hours to be given: its file is added to the release afterwards, or with
"Re-run failed jobs" if GitHub gave none.

## Licence

By contributing you accept that your code is published under the [GPL-3.0](../LICENSE), like the rest of the project.
