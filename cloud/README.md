# Workday polling on AWS

I run eight Workday shard polls in Lambda at :00 and :30 UTC. The coordinator
waits for the workers, signs the fresh S3 objects for one hour, and starts
`poll.yml` with the shards that made it. At :15 and :45 UTC it starts a
fast-only run. GitHub Actions polls the fast sources, merges, enriches, and
publishes to Pages. I keep the GitHub :17 UTC schedule as an hourly backstop.
S3 expires the poll shards after two days.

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
