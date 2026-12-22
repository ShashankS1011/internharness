<div align="center">

# InternHarness

**Find internships you can actually apply to, straight from company job boards, and get them ranked for you by the AI you already use.**

[**Browse the internships**](https://arnoldokoye.github.io/internharness/) · [**Use it with your AI**](#use-it-with-your-ai) · [How it works](#how-it-works) · [FAQ](#faq)

![Feed updated](https://img.shields.io/github/last-commit/arnoldokoye/internharness/data?label=feed%20updated&style=flat-square)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)
![MIT license](https://img.shields.io/github/license/arnoldokoye/internharness?style=flat-square)

<img src="docs/site.png" alt="The InternHarness site: a search box and the US tech internships posted today, newest first" width="800">

</div>

---

I'm Arnold Okoye, a data sciences student at Penn State. I built InternHarness because I was tired of two things: lists full of roles I couldn't apply to, and finding out about a posting a week after it went up. It checks about 3,500 company job boards for software, data, AI/ML and other tech internships, and it reads each posting for the rules about who can apply.

## Two ways to use it

| | **Browse the feed** | **Use it with your AI** |
|---|---|---|
| **What you get** | Every US tech internship we find, newest first, with filters for who can apply | A ranked shortlist made for you, a plan for what to build next, and drafts for your applications |
| **What you need** | A web browser | A Mac or Linux computer (Windows works through WSL), Python 3.11+, and Claude Code, Codex or Gemini (through Antigravity) |
| **Setup** | None. [Open the site](https://arnoldokoye.github.io/internharness/) | About 10 minutes. [Start here](#use-it-with-your-ai) |
| **Cost** | Free | Free. It runs on the AI plan you already have |

## What makes it different

- **Straight from the source.** Listings come from the companies' own job boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workable and Workday), so you see a posting soon after the company puts it up.
- **Filtered by who can apply.** Citizenship, visa sponsorship, OPT/CPT, export-control (US persons only) rules, graduation year, degree level, major, location and more. Every tag links to the exact sentence in the posting, so you can check it yourself.
- **Ranked for you, with reasons.** Your AI shows the roles that fit your skills and explains why, with quotes from the posting.
- **Your information stays yours.** Your profile and stories live in a folder on your computer. They go to the AI you choose and never to me or to InternHarness.
- **It never applies for you.** It drafts and you decide. You click Submit yourself.

## Use it with your AI

**What you need:** Python 3.11 or newer and one AI coding tool: [Claude Code](https://docs.anthropic.com/en/docs/claude-code), [Codex CLI](https://github.com/openai/codex) or Gemini through [Antigravity](https://antigravity.google/). A $20 plan is enough.

**1. Install it**

```sh
git clone --single-branch --branch main --depth 1 https://github.com/arnoldokoye/internharness.git
cd internharness
python -m venv .venv && source .venv/bin/activate
python -m pip install ".[agent]"
```

**2. Make a private folder for your search and connect your AI** (pick your tool)

```sh
mkdir -p ~/internharness-workspace && cd ~/internharness-workspace
ih --root "$PWD" setup --client claude     # or: codex, antigravity
```

**3. Download today's internships**

```sh
ih --root "$PWD" sync
```

**4. Open your AI in that folder and start**

- Claude Code: run `/ih-intake`
- Codex: run `$ih-intake`
- Gemini (Antigravity): ask it to "use the ih-intake skill"

It asks what you're looking for (software, data or AI/ML), how much time you have each week, and about something you've built. You can paste part of your resume or skip it. It turns your answers into short "stories" about your skills, and you confirm each one before it counts.

**5. Ask for what you need**

- *"Show me my best matches."* Your top roles, why each one fits, and anything you should double-check, like sponsorship.
- *"What should I build next?"* A small project aimed at the skills your target roles keep asking for.
- *"Help me apply to the second one."* A draft built only from your confirmed stories. You edit it and submit it yourself.
- *"Fill in the application for the second one."* Your AI gets the form ready in your browser and stops before Submit. You check it and click Submit yourself. Claude Code fills it through the Claude in Chrome extension. Codex fills it through its Chrome extension in a background tab. Gemini gives you a ready prompt to paste into Gemini in Chrome.

The [agent quickstart](docs/agent-quickstart.md) has every client's details. No AI? The same steps work as plain commands. Run `ih --help`.

## How it works

1. **Collect.** GitHub Actions and a small AWS service check the company job boards every 10 to 30 minutes and keep the internships.
2. **Read.** Each posting is read for skills and for the rules about who can apply. Every rule keeps the sentence it came from.
3. **Publish.** The results go into a public feed and the [website](https://arnoldokoye.github.io/internharness/).
4. **Match.** On your computer, InternHarness compares the feed with your confirmed skills and the details you gave (year, major, citizenship, location). Roles you qualify for come first, and roles that clearly rule you out drop to the bottom.

The ranking is plain code, so it gives the same answer every time and costs nothing to run. In my last blind test, an AI judge acting as a career advisor said 83% of a new student's top 10 were worth applying to, against 30% for random roles in the same field.

## Privacy

Your profile, stories, plans and drafts are files in your own workspace folder. InternHarness downloads public job postings and sends nothing about you anywhere. Whatever you share with your AI goes to that AI company under its own terms, the same as any other chat. You can also skip the AI and use the commands on their own.

## FAQ

**Is it really free?** Yes. The feed and the code are free and open source (MIT). The AI part runs on whatever plan you already have.

**Does it apply to jobs for me?** No. It finds, ranks, drafts and can fill in the form, but it always stops before Submit. You review everything and click Submit yourself.

**How accurate are the "who can apply" filters?** In my last check, 97% of the jobs it hid really did rule the student out. When a posting is unclear, the job stays in your list marked "check eligibility" with the sentence to read, so it doesn't disappear. Always read the posting before you apply.

**Some jobs have no description. Why?** Some job boards only share full descriptions one posting at a time, so those fill in over a few hours. When you run a match, InternHarness fetches any missing descriptions for your shortlist right away.

**I'm on Windows.** Use [WSL](https://learn.microsoft.com/windows/wsl/install), then follow the same steps. The website works everywhere.

**Something's wrong with a tag.** Click the tag on the website, then **Report this tag**. That opens a pre-filled issue.

## Contributing

Want to add a company or fix a tag? [CONTRIBUTING.md](CONTRIBUTING.md) walks you through your first pull request, and [good first issues](https://github.com/arnoldokoye/internharness/labels/good%20first%20issue) are small and ready to pick up.

## For developers

How the pipeline works, how to run it locally, the feed format and the known limits are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

<sub>I built InternHarness with help from AI coding tools. Every change is tested before it ships. City names come from [GeoNames](https://www.geonames.org/) (CC BY 4.0). MIT licensed. See [LICENSE](LICENSE).</sub>
