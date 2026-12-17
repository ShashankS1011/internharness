#!/usr/bin/env bash
set -euo pipefail

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$script_dir/stack.sh"

read_stack_status || {
    stack_lookup_code=$?
    if [ "$stack_lookup_code" -ne 1 ]; then
        exit "$stack_lookup_code"
    fi
    printf 'Stack %s is already absent from %s.\n' "$stack_name" "$region"
    exit 0
}

case "$stack_status" in
    DELETE_IN_PROGRESS)
        aws_cli cloudformation wait stack-delete-complete --stack-name "$stack_name"
        exit 0
        ;;
    ROLLBACK_COMPLETE)
        # Initial stack creation failed before any files could be uploaded.
        ;;
    *)
        # Remove schedules and functions before emptying their bucket.
        if [ "$stack_status" != DELETE_FAILED ]; then
            deploy_stack PackageKey=
        fi
        bucket=$(stack_bucket)
        aws_cli s3 rm --only-show-errors --recursive "s3://$bucket/"
        ;;
esac

aws_cli cloudformation delete-stack --stack-name "$stack_name"
aws_cli cloudformation wait stack-delete-complete --stack-name "$stack_name"
