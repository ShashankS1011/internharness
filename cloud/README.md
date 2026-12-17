# Workday polling on AWS

I run eight Workday shard polls in Lambda at :00 and :30 UTC. Workers stop
starting boards with about 45 seconds left and save completed observations.
The coordinator signs the shards that finish before its deadline for one hour
and always dispatches `poll.yml` on Workday ticks. It logs an error if none
are available. At :15 and :45 UTC it dispatches a fast-only run if no
`poll.yml` run is queued or in progress. The GitHub :17 UTC schedule remains
an hourly backstop. S3 expires poll shards after two days.

GitHub Actions polls the fast sources and downloads Workday shards of up to
20 MB from the configured bucket in `us-east-2`. If a mixed merge fails, it
retries with the fast shard. Workday enrichment, stale closures during
enrichment, and cache pruning are scoped to boards advanced by the merge.

The workflow commits `state/workday_backlog.json` to the data branch after
enrichment. It queues postings that need a description, up to 100 per shard and
20 per host. It sorts by fewest failed attempts, then oldest last attempt
(first seen for untried postings). After five failures it stops queueing that
listing. A changed listing or one reopened by a poll gets a fresh budget.
Lambda reads the public backlog after each listing poll and makes
up to 40 detail requests for successfully polled boards within a 25-second window
that includes the backlog download. It leaves 45 seconds for the shard write
and stops requesting a tenant host after two detail HTTP 429s. Missing or
unavailable backlogs leave listing polls usable.

GitHub fills descriptions and tags for open Workday postings using details that
match the current listing hash and the board's new observation. Unavailable
responses count as failed description attempts. Workday lifecycle follows the
listing polls, with closure after two complete-board misses or under the
21-day stale rule. Malformed or oversized optional details are dropped while
the listing results are kept. The workflow fetches other ATS details as before.
The local enrich command can still fetch Workday directly when invoked without
`--workday-details`.

## Deploy and rotate the token

I first land the workflow on GitHub's default branch. I create a fine-grained
PAT for `arnoldokoye/internharness` with Actions read/write. I run these from
the repo root with AWS CLI v2 configured and Python 3.11 or newer with pip.

```bash
IFS= read -r -s GITHUB_TOKEN
printf '%s' "$GITHUB_TOKEN" | aws --region us-east-2 ssm put-parameter --name /internharness/github_token --type SecureString --tier Standard --value file:///dev/stdin --tags Key=project,Value=internharness
unset GITHUB_TOKEN
bash cloud/deploy.sh
```

The deploy script checks that the SSM parameter exists using metadata only.
After the first deploy, I add the GitHub repository variable
`IH_SHARD_BUCKET` under **Settings → Secrets and variables → Actions →
Variables** and set it to the bucket name printed by the script. I update the
variable if the bucket is replaced. Workday downloads are disabled until it is set.

To rotate, I put the new PAT with the same command, using `--overwrite` in place
of `--tags Key=project,Value=internharness`. The coordinator reads SSM on each
run. I revoke the old PAT after I see the next dispatch succeed. The deploy
script defaults to `us-east-2` and the `internharness-workday` stack.

## Cost

I estimate about 289,000 GB-s in a 30-day month if the eight 512 MB workers
average 47 seconds, the 256 MB coordinator waits 50 seconds on Workday runs,
and fast-only dispatches take about a second. That is roughly 72% of [Lambda's
400,000 GB-s monthly free tier](https://aws.amazon.com/lambda/pricing/). Actual
duration and other account usage determine whether I go over. S3, log storage,
and data transfer can add charges.

## Tear down

I run `bash cloud/teardown.sh` with the same region and stack name I used for
deploy. It removes both schedules, the Lambdas, their roles and logs, and the
bucket with its shards and deployment packages. The PAT parameter is managed
separately. I delete it and revoke the PAT when I no longer need either.
