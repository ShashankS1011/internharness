# InternHarness

I'm Arnold Okoye, a data sciences student at Penn State. I built InternHarness to track software, data, and tech internships straight from company job boards and filter them by who can actually apply.

Every 10 minutes, a GitHub Actions workflow polls ~3,500 public ATS boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, and Workday), extracts eligibility tags from job descriptions with verbatim quotes, and publishes a static feed to GitHub Pages.

## Why I built it

- **Straight from company boards.** Listings come directly from public ATS endpoints instead of slow aggregators or reposted links.
- **Eligibility-filtered.** You can filter by US citizenship requirements, visa sponsorship, graduation year, degree level, role family, and term. Every tag links back to the exact sentence in the posting. Unverified roles stay visible and clearly marked so you don't miss valid listings.
- **Freshness first.** New postings sort to the top using real ATS publish dates (including Workday detail start dates) and exact first-seen timestamps. Older year-round listings are hidden behind a 30-day default window with an option to include them.
- **Fast and private.** Filtering and your saved/applied tracker run locally in the browser with no accounts, no tracking, and JSON/CSV export.

## Use your own AI agent

The local agent tools can help you rank roles, plan practice, and prepare application drafts. Student data you share through the agent workflow goes to the AI agent you choose and is never sent to InternHarness or its author. Your agent provider may process that data under its own terms. [Agent quickstart](docs/agent-quickstart.md)

## How it works

```text
  ~3,500 public ATS boards
  (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday)
               |
               v
  +-----------------------------+
  | GitHub Actions (every 10m)  |
  |  - 1 fast shard (5 ATSes)   |
  |  - 8 Workday shards         |
  |    (facet narrowing +       |
  |     rotating deep sweep)    |
  +-----------------------------+
               |
               v
  +-----------------------------+      +---------------------------+
  | Merge & state update        | <--- | data branch               |
  |  - closure rules            |      |  - state.json             |
  |  - first_seen_exact         |      |  - seed_history.json      |
  |  - optional seed backfill   |      |  - descriptions.jsonl.gz  |
  +-----------------------------+      +---------------------------+
               |
               v
  +-----------------------------+
  | Enrich & rule tags          |
  |  - cached descriptions      |
  |  - Workday detail dates     |
  |  - deterministic rule tags  |
  +-----------------------------+
               |
               v
  +-----------------------------+
  | Static feed + GitHub Pages  |
  |  - site/feed/v1.json        |
  |  - site/feed/new_today.json |
  |  - static HTML/CSS/JS site  |
  +-----------------------------+
```

## Run locally

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[agent,test]"
```

Poll one or more boards, merge into local state, and enrich descriptions:

```bash
python -m internharness poll --ats greenhouse --board greenhouse:geniussports --out shards/gh.json
python -m internharness merge shards/gh.json --state data/state.json --feed-dir site/feed
python -m internharness enrich --state data/state.json --cache data/state/descriptions.jsonl.gz --feed-dir site/feed
python -m internharness stats --state data/state.json
```

Optional: seed initial `first_seen_at` and posted dates from a local CSV (`url,first_seen_at,date_posted`). Only mapped posting IDs and dates are written—no URLs leave the input file:

```bash
python -m internharness seed-history --history history.csv --out data/seed_history.json
python -m internharness merge shards/*.json --state data/state.json --feed-dir site/feed --seed-history data/seed_history.json
```

Preview the static site locally (a sample dev feed is bundled at `site/feed/v1.json`):

```bash
python -m http.server -d site 8000
```

Run the full test suite, including the MCP adapter and privacy checks:

```bash
python -m pytest --fail-on-skip
node --test site/lib.test.mjs
```

## Public feed schema

`site/feed/v1.json` and `site/feed/new_today.json` publish normalized postings with required fields `id`, `company`, `title`, `location`, `url`, `ats`, `first_seen_at`, `first_seen_exact`, `ats_published_at`, `term_guess`, `role_family`, `us_flag`, `tags`, and `tag_status`.

Postings may also carry one optional field:

- `description_source` (optional string): provenance of the description text used for tagging and local analysis. Values are `"cxs"` (Workday CXS detail endpoint), `"jsonld"` (public job page JSON-LD fallback), or `"sibling:<posting_id>"` (shared from a near-duplicate posting with the same normalized title on the same Workday tenant board until replaced by the posting's own text).

## Report a wrong tag

Click any tag chip on a posting card to inspect its verbatim quote, then click **Report this tag** (or **Report wrong tag** at the bottom of the card). That opens a pre-filled GitHub issue with the posting ID, URL, tag name, and current value.

## Limits

- **Rule tags only so far.** Eligibility tags come from conservative deterministic rules. When a posting uses unusual phrasing or omits eligibility details, it stays unverified rather than guessing.
- **GitHub Actions cron can run late.** The schedule is set to every 10 minutes, but GitHub can delay scheduled runs under heavy load.
- **Large Workday tenants sweep incrementally.** Tenants with more than 100 matching roles use server-side intern facets when exposed and rotate through deeper pages across runs.
- **No live guarantee between polls.** A company can close a role right after a poll completes. Incomplete boards confirm closures via detail checks or after 21 days unseen.

## License

MIT. See [LICENSE](LICENSE).
