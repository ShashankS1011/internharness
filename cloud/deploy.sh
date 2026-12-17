#!/usr/bin/env bash
set -euo pipefail

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(dirname -- "$script_dir")
. "$script_dir/stack.sh"
python=${PYTHON:-python3}
token_parameter=${GITHUB_TOKEN_PARAMETER:-/internharness/github_token}
github_ref=${GITHUB_REF:-main}

printf 'Create the GitHub token parameter once after reading the PAT into GITHUB_TOKEN.\n'
printf '  printf '\''%%s'\'' "$GITHUB_TOKEN" | aws --region %q ssm put-parameter --name %q --type SecureString --tier Standard --value file:///dev/stdin --tags Key=project,Value=internharness\n' \
    "$region" "$token_parameter"

parameter_count=$(aws_cli ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=$token_parameter" \
    --query 'length(Parameters)' --output text)
if [ "$parameter_count" != 1 ]; then
    printf 'SSM parameter %s must exist before deploying the schedules.\n' "$token_parameter" >&2
    exit 1
fi

build_dir=$(mktemp -d "${TMPDIR:-/tmp}/internharness-lambda.XXXXXXXX")
trap 'rm -rf -- "$build_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -p "$build_dir/package/cloud"
"$python" - "$repo_dir/pyproject.toml" > "$build_dir/requirements.txt" <<'PY'
import sys
import tomllib

with open(sys.argv[1], "rb") as source:
    print(*tomllib.load(source)["project"]["dependencies"], sep="\n")
PY
"$python" -m pip install --platform manylinux2014_aarch64 --only-binary=:all: \
    --python-version 3.12 --target "$build_dir/package" --no-compile \
    --requirement "$build_dir/requirements.txt" typing_extensions
cp -RL "$repo_dir/internharness" "$build_dir/package/"
cp "$script_dir/worker.py" "$script_dir/coordinator.py" "$build_dir/package/cloud/"

# A stable archive and immutable key let CloudFormation detect changed code
# and find the prior archive if a stack update needs to roll back.
package_key=$("$python" - "$build_dir/package" "$build_dir/lambda.zip" <<'PY'
import hashlib
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

package, target = map(Path, sys.argv[1:])
with ZipFile(target, "w") as archive:
    for source in sorted(package.rglob("*")):
        relative = source.relative_to(package)
        if source.is_file() and "__pycache__" not in relative.parts:
            entry = ZipInfo(relative.as_posix())
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, source.read_bytes(), compress_type=ZIP_DEFLATED)

with target.open("rb") as source:
    print(f"deployment/{hashlib.file_digest(source, 'sha256').hexdigest()}.zip")
PY
)

if read_stack_status; then
    if [ "$stack_status" = ROLLBACK_COMPLETE ]; then
        printf 'Stack %s rolled back during creation. Run teardown.sh before deploying again.\n' "$stack_name" >&2
        exit 1
    fi
else
    stack_lookup_code=$?
    if [ "$stack_lookup_code" -ne 1 ]; then
        exit "$stack_lookup_code"
    fi
    deploy_stack PackageKey=
fi

bucket=$(stack_bucket)
aws_cli s3 cp --only-show-errors "$build_dir/lambda.zip" "s3://$bucket/$package_key"
deploy_stack "PackageKey=$package_key" "GitHubTokenParameter=$token_parameter" "GitHubRef=$github_ref"
printf 'Set the GitHub repository variable IH_SHARD_BUCKET to %s.\n' "$bucket"
