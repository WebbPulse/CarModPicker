output "aws_account_id" {
  description = "AWS account ID Terraform is deploying into"
  value       = data.aws_caller_identity.current.account_id
}

output "aws_region" {
  description = "AWS region being deployed to"
  value       = data.aws_region.current.region
}

output "cloudfront_domain" {
  description = "CloudFront distribution domain name"
  value       = module.frontend.distribution_domain_name
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID (needed for cache invalidations)"
  value       = module.frontend.distribution_id
}

output "frontend_bucket" {
  description = "S3 bucket name for the frontend SPA"
  value       = module.frontend.bucket_name
}

output "domain_name" {
  description = "Domain this environment serves (null without a custom domain)"
  value       = local.custom_domain ? local.domain_name : null
}

output "route53_zone_id" {
  description = "Hosted zone id for domain_name (null without a custom domain)"
  value       = module.staging_dns.zone_id
}

output "route53_zone_name_servers" {
  description = "Name servers of the hosted zone; in staging these are what the parent-zone NS delegation points at"
  value       = module.staging_dns.name_servers
}

output "frontend_url" {
  description = "Public origin of the SPA (custom domain, or the CloudFront hostname)"
  value       = local.frontend_url
}

output "github_actions_role_arn" {
  description = "IAM role ARN for GitHub Actions OIDC deployments"
  value       = module.github_actions_role.role_arn
}

output "github_actions_ci_role_arn" {
  description = "IAM role ARN for pull request CI: read only CodeArtifact access, no deploy permissions. Set it as the CI_AWS_ROLE_ARN repository variable, taking the staging workspace's value since pull request checks resolve the same read only package either way."
  value       = module.github_actions_ci_role.role_arn
}

output "api_invoke_url" {
  description = "HTTP API default execute-api endpoint (disabled while the staging access gate is on)"
  value       = module.api.api_endpoint
}

output "api_id" {
  description = "HTTP API id. Value for E2E_API_ID on the matching GitHub Environment, which the post deploy suite reads the live routes with."
  value       = module.api.api_id
}

output "api_access_log_group" {
  description = "Gateway access log group. Value for E2E_ACCESS_LOG_GROUP on the matching GitHub Environment, which the route cut assertions correlate against."
  value       = module.api.access_log_group_name
}

output "api_url" {
  description = "Public API origin (custom domain, or the execute-api endpoint without one). Use frontend_api_base_url for VITE_API_URL."
  value       = local.api_url
}

output "frontend_api_base_url" {
  description = "Value for VITE_API_URL on the matching GitHub Environment: the API host in every environment, staging access gate included"
  value       = local.frontend_api_base_url
}

output "staging_access_gate_hosted_ui" {
  description = "Cognito hosted UI base URL of the staging access gate (null when the gate is off)"
  value       = one(module.staging_access_gate[*].hosted_ui_domain)
}

output "staging_access_gate_user_pool_id" {
  description = "Cognito user pool id of the staging access gate (null when the gate is off)"
  value       = one(module.staging_access_gate[*].user_pool_id)
}

output "staging_access_gate_ssm_parameter_name" {
  description = "SSM SecureString holding the x-origin-verify value (null when the gate is off). Value for E2E_GATE_SSM_PARAMETER on the staging GitHub Environment; the suite reads it with decryption and never prints it."
  value       = one(module.staging_access_gate[*].origin_verify_ssm_parameter_name)
}

output "e2e_gate_signing_key_ssm_parameter_name" {
  description = "SSM SecureString holding the RSA private key the staging gate signs CloudFront cookies with (null when the gate is off). Value for E2E_GATE_SIGNING_KEY_SSM_PARAMETER on the staging GitHub Environment; the suite reads the key with decryption to mint its own session cookies and never prints it."
  value       = one(module.staging_access_gate[*].signing_key_ssm_parameter_name)
}

output "e2e_gate_key_pair_id" {
  description = "CloudFront public key id the staging gate trusts (null when the gate is off). Value for E2E_GATE_KEY_PAIR_ID on the staging GitHub Environment; it rides in the CloudFront-Key-Pair-Id cookie alongside the policy and the signature."
  value       = one(module.staging_access_gate[*].signing_key_pair_id)
}

output "e2e_gate_cookie_domain" {
  description = "Domain the staging gate scopes its signed session cookies to (null when the gate is off). Value for E2E_GATE_COOKIE_DOMAIN on the staging GitHub Environment, so the suite scopes the cookies it mints exactly as the login Lambda does."
  value       = one(module.staging_access_gate[*].cookie_domain)
}

output "dynamodb_table_names" {
  description = "DynamoDB table names keyed by table suffix"
  value       = module.dynamodb.table_names
}

output "domain_lambda_function_names" {
  description = "Per-domain Lambda function name keyed by domain. This is the key deploy-backend.yml builds its function-image map on, and the name its existing-functions job probes with get-function-configuration before handing the map to UpdateFunctionCode."
  value       = { for name, fn in module.lambda_domain : name => fn.function_name }
}

output "domain_lambda_function_arns" {
  description = "Per-domain Lambda function ARN keyed by domain. Row 14's API Gateway integrations and the alarm module's function list in row 15 both read this rather than rebuilding the ARN from the account id and the region."
  value       = { for name, fn in module.lambda_domain : name => fn.function_arn }
}

output "domain_lambda_log_group_names" {
  description = "Per-domain CloudWatch log group name keyed by domain. Row 15 merges these into the alarm module's error_log_groups, and a responder tailing one domain does not have to guess the group from the function name."
  value       = { for name, fn in module.lambda_domain : name => fn.log_group_name }
}

output "dynamodb_stream_arns" {
  description = "Latest stream ARN keyed by table, for the four streamed tables only. This is what an event source mapping's event_source_arn takes in rows 24 and 25. A table without a stream is absent rather than null, so a consumer indexing this map fails at plan time on a table that was never streamed rather than passing null to the mapping."
  value       = { for name in keys(local.dynamodb_stream_view_types) : name => module.dynamodb.stream_arns[name] }
}

output "stream_consumer_dlq_arns" {
  description = "Stream consumer dead letter queue ARN keyed by table. This is what an event source mapping's on_failure destination_config takes: the mapping writes the metadata of a batch it could not process here after its retries are spent."
  value       = { for key, q in aws_sqs_queue.stream_dlq : key => q.arn }
}

output "work_queue_arns" {
  description = "Work queue ARN keyed by job, for the two asynchronous seams. part-purge is row 28 and user-delete is row 30."
  value       = { for key, q in module.work_queue : key => q.queue_arn }
}

output "work_queue_urls" {
  description = "Work queue URL keyed by job. A producer sends with the URL rather than the ARN, so the tombstone writer in rows 28 and 30 reads this one."
  value       = { for key, q in module.work_queue : key => q.queue_url }
}

output "work_queue_dlq_arns" {
  description = "Work queue dead letter queue ARN keyed by job. Named by the redrive policy on the queue itself, so a consumer needs this only to drain one by hand."
  value       = { for key, q in module.work_queue : key => q.dead_letter_queue_arn }
}

output "stream_consumer_function_names" {
  description = "Stream consumer Lambda function name keyed by consumer. deploy-backend.yml adds these to the function-image map it hands to UpdateFunctionCode, pointing each at the image of the domain it runs, and its existing-functions job probes them the same way it probes a domain function."
  value       = { for name, fn in module.lambda_stream_consumer : name => fn.function_name }
}

output "stream_consumer_function_arns" {
  description = "Stream consumer Lambda function ARN keyed by consumer. The event source mappings read this in-module; it is exported so an operator can find the function behind a stalled shard without a console lookup."
  value       = { for name, fn in module.lambda_stream_consumer : name => fn.function_arn }
}

output "stream_consumer_log_group_names" {
  description = "Stream consumer CloudWatch log group name keyed by consumer. Folded into the alarm module's error_log_groups in monitoring.tf, and the group to tail when the votes stream DLQ is not empty."
  value       = { for name, fn in module.lambda_stream_consumer : name => fn.log_group_name }
}

output "stream_consumer_event_source_mapping_uuids" {
  description = "Event source mapping UUID keyed by consumer. This is the id `aws lambda get-event-source-mapping` takes, which is how you read the mapping's LastProcessingResult and its state when records are not being consumed."
  value       = { for name, fn in module.lambda_stream_consumer : name => one(values(fn.dynamodb_stream_event_source_mapping_uuids)) }
}

output "lambda_api_function_name" {
  description = "Name of the consolidated API function, null until lambda_api_bootstrap_artifact is set."
  value       = one(module.lambda_api[*].function_name)
}

output "lambda_api_worker_function_names" {
  description = "Worker key to function name of the lambda-api workers, empty until lambda_api_bootstrap_artifact is set."
  value       = { for k, w in try(module.lambda_api[0].workers, {}) : k => w.function_name }
}

output "lambda_deploy_targets" {
  description = "Function name to the aliases the deploy job moves after publishing it. Set the GitHub Environment variable LAMBDA_DEPLOY_TARGETS to its JSON. Empty until lambda_api_bootstrap_artifact is set."
  value       = try(module.lambda_api[0].deploy_targets, {})
}

output "lambda_api_worker_routes" {
  description = "The WORKER_ROUTES table the worker dispatcher reads: each event source ARN, the consumer its batches go to, and the alias its mapping invokes when the source feeds more than one consumer. Its preconditions are the checks the worker makes at cold start, so a bad table fails the plan rather than the first batch."
  value       = local.lambda_api_worker_routes

  precondition {
    condition     = length(local.lambda_api_worker_routes) > 0
    error_message = "WORKER_ROUTES lists no route, so the worker would refuse every batch."
  }

  precondition {
    condition     = alltrue([for route in local.lambda_api_worker_routes : contains(local.lambda_api_worker_consumers, route.consumer)])
    error_message = "Every WORKER_ROUTES consumer must be one the worker knows: ${join(", ", local.lambda_api_worker_consumers)}."
  }

  precondition {
    condition = alltrue([
      for route in local.lambda_api_worker_routes :
      can(regex("^arn:aws[a-z-]*:(dynamodb:[a-z0-9-]+:[0-9]{12}:table/[A-Za-z0-9_.-]+/stream/[^/[:space:]]+|sqs:[a-z0-9-]+:[0-9]{12}:[A-Za-z0-9_-]+(\\.fifo)?)$", route.source_arn))
    ])
    error_message = "Every WORKER_ROUTES source_arn must be a DynamoDB stream ARN or an SQS queue ARN."
  }

  precondition {
    condition     = length(distinct(local.lambda_api_worker_route_keys)) == length(local.lambda_api_worker_route_keys)
    error_message = "WORKER_ROUTES repeats a source_arn on the same alias."
  }

  precondition {
    condition = alltrue([
      for source in local.lambda_api_worker_route_sources :
      length([for route in local.lambda_api_worker_routes : route if route.source_arn == source]) == 1 ||
      alltrue([for route in local.lambda_api_worker_routes : route.alias != null if route.source_arn == source])
    ])
    error_message = "A source feeding more than one consumer must name the alias on every one of its routes."
  }
}

output "e2e_identity_route_keys" {
  description = "JSON array of the METHOD /path route keys the staging access gate requires an identity access token on (null when the gate is off). Value for E2E_IDENTITY_ROUTE_KEYS on the staging GitHub Environment, which Platform publishes; an empty array means the gate enforces no route."
  value       = length(module.staging_access_gate) == 0 ? null : jsonencode(module.staging_access_gate[0].identity_jwt_route_keys)
}
