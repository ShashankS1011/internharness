region=${AWS_REGION:-us-east-2}
stack_name=${STACK_NAME:-internharness-workday}

# Leave room for the -coordinator suffix on the Lambda function name.
stack_name_pattern='^[A-Za-z][A-Za-z0-9-]{0,51}$'
if ! [[ "$stack_name" =~ $stack_name_pattern ]]; then
    printf 'STACK_NAME must start with a letter and contain at most 52 letters, digits, or hyphens.\n' >&2
    exit 1
fi

aws_cli() {
    aws --no-cli-pager --region "$region" "$@"
}

read_stack_status() {
    if stack_status=$(aws_cli cloudformation describe-stacks --stack-name "$stack_name" \
        --query 'Stacks[0].StackStatus' --output text 2>&1); then
        return 0
    fi
    case "$stack_status" in
        *ValidationError*"Stack with id $stack_name does not exist"*) return 1 ;;
        *) printf '%s\n' "$stack_status" >&2; return 2 ;;
    esac
}

deploy_stack() {
    aws_cli cloudformation deploy --stack-name "$stack_name" \
        --template-file "$script_dir/stack.yml" --capabilities CAPABILITY_IAM \
        --tags project=internharness --no-fail-on-empty-changeset \
        --parameter-overrides "$@"
}

stack_bucket() {
    local bucket
    bucket=$(aws_cli cloudformation describe-stacks --stack-name "$stack_name" \
        --query 'Stacks[0].Outputs[?OutputKey==`BucketName`].OutputValue | [0]' --output text) || return
    if [ -z "$bucket" ] || [ "$bucket" = None ]; then
        printf 'Stack %s did not return a bucket name.\n' "$stack_name" >&2
        return 1
    fi
    printf '%s\n' "$bucket"
}
