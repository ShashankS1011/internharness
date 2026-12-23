# Contributing to InternHarness

InternHarness helps students find internships they can actually apply to. If you've searched for one, you already know enough to help.

## Your first pull request

1. Pick an issue labeled `good first issue` and comment that you want it. I'll assign it to you. If you go quiet for 7 days, I may open it up again.
2. Fork the repo, then clone only `main`. The full history includes 4 GB of feed data you don't need.

   ```sh
   git clone --single-branch --branch main --depth 1 https://github.com/YOUR-USERNAME/internharness.git
   cd internharness
   python3 -m venv .venv && source .venv/bin/activate
   pip install -e ".[agent,test]"
   ```

   You need Python 3.11 or newer. Check with `python3 --version`. The Python that comes with a Mac is older, and it fails with a confusing `setup.py not found` error. On Windows, do this inside [WSL](https://learn.microsoft.com/windows/wsl/install).

3. Make the change, and add a test that fails without it.
4. Run the checks:

   ```sh
   python -m pytest
   node --test site/lib.test.mjs site/accessibility.test.mjs
   ```

   Two tests only run on a Mac, so they're skipped on Linux and WSL. GitHub runs the same checks on your pull request.

   Can't get the tests running? Open the pull request anyway, say what went wrong, and we'll use GitHub's run. Don't drop an issue over setup trouble.

5. Open a pull request with `Fixes #123` and one or two sentences on what changed and how you checked it.

Stuck? Open a draft pull request and ask. Half-finished is fine.

## What makes a good change

- One problem per pull request.
- Use a real posting as the example, and link it.
- For eligibility tags, a wrong tag is worse than a missing one. If the wording is unclear, leave it untagged.
- For a new company source, use a public endpoint that needs no login, check the site's robots.txt and terms first, and keep request rates low. If it blocks automated requests, stop there and say so in the issue. That's a useful answer too.

## AI tools

You can use them. I do. Read every line before you submit it, run it, and be ready to explain it in review.

## Credit

Every merged contributor is listed in the README and the release notes.
