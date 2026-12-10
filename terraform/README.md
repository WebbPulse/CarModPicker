# Terraform: CarModPicker AWS Infrastructure

One root module, applied by two workspaces on the WebbPulse control plane at `terraform.webbpulse.com`:

| Workspace | AWS account | VCS branch | `environment` | `staging_profile` |
| --- | --- | --- | --- | --- |
| `CarModPicker` | 734702670403 | `main` | `production` | n/a |
| `CarModPicker-staging` | 748861776298 | `staging` | `staging` | `full` or `reduced` |

There is no backend block: the control plane's runner writes an S3 backend for each run, keyed by workspace id. AWS credentials come from the workspace's run role, so the local checkout needs none.
`required_version` is pinned to the workspace's exact engine version; change both together.

**Manual apply is the real gate on production.** A merge to `main` cannot change AWS by itself: it queues a run, and someone has to confirm the apply.

## What this builds

Single region, `us-west-2`. Route 53 and ACM for the served domain, CloudFront and S3 for the SPA, an HTTP API in front of nine per-domain Lambda container images plus stream consumers, DynamoDB tables, SQS queues, S3 for user images and crawl data, SES, Secrets Manager, CloudWatch alarms and X-Ray Transaction Search. The CloudFront certificate is issued in `us-east-1` through the `aws.us_east_1` alias; the API certificate is regional. There is no VPC and no NAT Gateway.

Most of the stack comes from `terraform.webbpulse.com/WebbPulse/platform-modules/aws` submodules: `staging-dns`, `http-api`, `staging-access-gate`, `spa-frontend`, `ecr-repository`, `lambda-function`, `app-secrets`, `identity` and `github-actions-role`. Hand written is what a single-provider module cannot own: the ACM certificates, the CloudFront Function, and the SES records.

## File map

Flat root module; file names say what they own. The ones worth knowing before you read anything else:

- `lambda_domains.tf`: the nine domain functions, `media`, `build-logs`, `moderation`, `vehicles`, `admin`, `build-lists`, `identity`, `catalog` and `users`, plus `var.bootstrap_image_digests` and a runtime IAM policy each. `lambda_stream_consumers.tf` adds the stream and work-queue consumers, each running its domain's image with a different `command`, so one deploy call updates both.
- `apigateway.tf`: `module "api"`, explicit per-domain proxy route keys with `default_integration = null`, so an unmatched path is a gateway 404 rather than falling through.
- `dynamodb_tables.json`: generated from `backend/app/common/db/dynamo/tables.py` by `backend/scripts/export_dynamo_tables.py`. Edit the Python, not the JSON; a backend test fails when the two drift. Four tables carry `NEW_AND_OLD_IMAGES` streams: `users`, `parts`, `votes`, `part_listings`.
- `outputs.tf`: everything the deploy workflows read, mapped below.

## Staging profiles

`staging_profile` is `reduced` or `full`. `none` is rejected by a variable validation: a staging workspace with nothing in it should not exist.

- **`full`** (intended): everything `reduced` builds plus real DNS, served as `staging.carmodpicker.com`, `www.staging.carmodpicker.com` and `api.staging.carmodpicker.com`. The staging account owns the child hosted zone, and the same apply writes its `NS` delegation into the parent zone in the production account through the `aws.parent_dns` alias, which assumes `route53_write_role_arn` and targets `parent_route53_zone_id`. SES uses the domain identity exactly as production does.
- **`reduced`** (fallback while those two variables are absent): no custom domain. The frontend is served from the CloudFront hostname, the API from the `execute-api` endpoint, and SES sends from a mailbox identity.

Switching `reduced` to `full` changes `frontend_url` and `api_url`, so `VITE_API_URL` on the `staging` GitHub Environment has to be re-copied from `frontend_api_base_url` afterwards.

### Staging access gate

When `staging_access_gate = true` and the profile is `full`, `staging_access_gate.tf` instantiates the `staging-access-gate` submodule, every edit gated so the production plan is a no-op. CloudFront gains the gate's login origin, `trusted_key_groups` on the default behavior and ordered behaviors for `/_auth/*` and `/index.html`. The HTTP API sets `disable_execute_api_endpoint = true` and puts the gate's REQUEST authorizer on its routes: it admits an `OPTIONS` preflight, a request carrying the `x-origin-verify` header, or a browser request carrying the gate's signed cookies, and 401s everything else. The deploy role gets `ssm:GetParameter` on `/carmodpicker-staging/access-gate/origin-verify`, for any pipeline step that must call the API directly. Outputs: `staging_access_gate_hosted_ui`, `staging_access_gate_user_pool_id`.

## Production cutover

Production was cut over from App Runner + RDS PostgreSQL to Lambda + DynamoDB on 2026-09-06, and the legacy VPC, RDS, ECR and App Runner resources were destroyed.

## Configuration

Each value lives in exactly one of four places.

| Where | What |
| --- | --- |
| `env/<environment>.tfvars`, committed | Non-secret config: `bootstrap_image_digests`, `identity_jwt_mode`, `domain_jwt_enforced`, the passkey flags, the OAuth client ids, `ephemeral_users_enabled` (staging), `aws_region` and `adopt_spans_log_group` (production). WebbPulse-Platform loads the file on every plan through the workspace's `TF_CLI_ARGS_plan` env var, and a `-var-file` value beats a workspace variable of the same name. |
| Workspace variables pushed by WebbPulse-Platform | `environment`, `staging_profile`, and on staging `parent_route53_zone_id`, `route53_write_role_arn`, `route53_read_role_arn` (assumed instead of the writer when the control plane exports `webbpulse_run_phase=plan`), `staging_access_gate`, `staging_access_users`. Never repeat these in a tfvars file. Production's `environment` is still set by hand on the workspace until Platform manages its variables. |
| `<prefix>/app` Secrets Manager JSON secret | `SECRET_KEY`, `EXTENSION_API_KEY`, `OAUTH_GOOGLE_CLIENT_SECRET`, `OAUTH_GITHUB_CLIENT_SECRET`, set by an operator with `webbpulse-config --prefix <prefix> secret set <KEY>`. Terraform declares only the generated `mfa_master_key` and keeps every other live key (`json_preserve_unmanaged`). An empty or absent `EXTENSION_API_KEY` means `POST /api/parts/price-history` accepts admin bearer tokens only; an OAuth client id with no secret is a provider that is not advertised. |
| `/<prefix>/config` SSM String parameter | Private non-secret config as a JSON object, owned by an operator and read by the `operator-config` module: `ses_verified_recipients`, the SES sandbox recipient identities. Change it with `aws ssm put-parameter --overwrite` carrying the whole object; the next plan follows it. |

`bootstrap_image_digests` and `adopt_spans_log_group` have gotchas below. `custom_domain_enabled`, `domain_name` and `email_from` are optional shaping overrides for a tfvars file.

## GitHub Environment variables and their outputs

The deploy workflows select the `production` or `staging` GitHub Environment from the branch and read every deploy-time value from it. Populate each from the matching workspace's outputs.

| Variable | Output |
| --- | --- |
| `AWS_DEPLOY_ROLE_ARN` | `github_actions_role_arn` |
| `FRONTEND_S3_BUCKET` | `frontend_bucket` |
| `CLOUDFRONT_DISTRIBUTION_ID` | `cloudfront_distribution_id` |
| `VITE_API_URL` | `frontend_api_base_url` |
| `CWS_EXTENSION_ID` | Chrome Web Store extension id, not a Terraform output |

`CI_AWS_ROLE_ARN` is repository-scoped rather than environment-scoped, because a `pull_request` job cannot read an Environment whose deployment branch policy admits only `main` and `staging`. Take the **staging** workspace's `github_actions_ci_role_arn`. That role holds read-only CodeArtifact access and `sts:GetServiceBearerToken` and nothing else, so pull request CI can mint a token for the private `webbpulse` and `@webbpulse/*` packages without being able to deploy.

Other hostname-bearing outputs worth knowing: `api_url`, `frontend_url`, `domain_name`, `route53_zone_id`, `route53_zone_name_servers`.

## Gotchas

- **An API Gateway route key cannot end in a slash.** The plan is green and the apply fails with a `BadRequestException`. The gateway does not normalise a trailing slash away for you at declaration time.
- **A path part is either a whole variable or a literal, never a variable embedded in a literal.** `GET /sitemap-{name}.xml` plans green and fails the apply the same way, which is why `local.sitemap_child_names` in `apigateway.tf` spells out one literal route key per child sitemap. A fifth child sitemap needs its name added there or it 404s at the gateway while still working on a direct invoke.
- **`aws/spans` is a reserved log group name.** `CreateLogGroup` rejects names beginning with `aws/`, so Terraform cannot create it: X-Ray creates it on the first span export and `transaction_search.tf` imports it to hold 7 day retention. An import block whose target does not exist is a plan time error, so a brand new account applies once with `adopt_spans_log_group = false`, generates one span, then sets it `true` and applies again.
- **`bootstrap_image_digests` is a create-time seed that expires out from under you.** It maps each domain to the `sha256:` digest that seeds `image_uri` at `CreateFunction` as `<repository url>@<digest>`, and an empty map turns `local.domain_functions_enabled` off for a fresh account. After creation `image_uri` is on the `lambda-function` module's `ignore_changes` list, so `deploy-backend.yml` owns every update and changing the map never touches an existing function. The ECR lifecycle policy keeps only the last three tagged images per repository, so a digest from an older deploy is expired. A speculative plan cannot detect it: the plan renders the image URI as a string and only `CreateFunction` resolves it, so the run is green and the apply fails partway through. **Refresh the map before any apply that creates a function**, from what is running now: `aws lambda get-function --function-name carmodpicker-<env>-<domain> --query Code.ResolvedImageUri`. A digest is used rather than a data source lookup by tag because the lifecycle policy would expire the looked-up tag and fail every later plan.
- **The ECR repositories use immutable tags**, so a workflow rerun for the same commit would fail on a tag that already exists. The build job skips instead, resolving the tag with `aws ecr batch-get-image`.
- **A DynamoDB stream view type cannot be edited once a stream exists.** Changing one mints a new stream ARN and silently detaches every consumer reading the old one.

## Conventions

- **Naming**: every resource name starts with `local.prefix`, `carmodpicker-<environment>`.
- **Tags**: `Project`, `Environment`, `ManagedBy=terraform`, applied globally via provider `default_tags`.
- **Secrets**: values live only in the `<prefix>/app` secret, set out of band, never in Terraform variables, state or plan output. The Lambda resolves `<prefix>/app` through `APP_SECRETS_ARN` on the first read of a secret field, not at import, so a function that reads no secret makes no call and needs no `secretsmanager:GetSecretValue` grant. No secret values live in outputs or version control.
- **Lambda code is not Terraform's**: every function is a container image and Terraform owns only the create.

## Local validation

```bash
terraform fmt -check -recursive terraform/
cd terraform && terraform init -backend=false && terraform validate
```

`terraform plan` runs on the control plane: plan-only on a pull request, and a plan held for confirmation on a push to the workspace's branch. `terraform init` needs `terraform login terraform.webbpulse.com` for the module registry.

## Teardown notes

DynamoDB tables set `point_in_time_recovery` and `deletion_protection` to `true` in production, so a production table cannot be destroyed without clearing protection first.
