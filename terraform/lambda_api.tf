locals {
  lambda_api_enabled = var.lambda_api_bootstrap_artifact != null

  lambda_api_count = local.lambda_api_enabled ? 1 : 0

  lambda_artifact_bucket = "webbpulse-lambda-artifacts-${data.aws_caller_identity.current.account_id}-${var.aws_region}"

  lambda_api_artifact_name = "carmodpicker-api"

  lambda_api_worker_key = "worker"

  lambda_api_table_arns = [
    "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.prefix}-*",
    "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.prefix}-*/index/*",
  ]

  lambda_api_stream_arns = [
    "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.prefix}-*/stream/*",
  ]

  lambda_api_ses_arns = [
    "arn:aws:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:identity/*",
    "arn:aws:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:configuration-set/${module.ses.configuration_set_name}",
  ]

  lambda_api_tables_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadWriteAppTables"
        Effect   = "Allow"
        Action   = local.dynamodb_domain_write_actions
        Resource = local.lambda_api_table_arns
      },
    ]
  })

  lambda_api_mail_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SendTransactionalMail"
        Effect   = "Allow"
        Action   = ["ses:SendEmail"]
        Resource = local.lambda_api_ses_arns
      },
    ]
  })

  lambda_api_user_images_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadWriteDeleteUserImageObjects"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = ["${module.user_images_bucket.bucket_arn}/*"]
      },
      {
        Sid      = "ListTheUserImagesBucket"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [module.user_images_bucket.bucket_arn]
      },
    ]
  })

  lambda_api_worker_events_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListStreams"
        Effect   = "Allow"
        Action   = ["dynamodb:ListStreams"]
        Resource = "*"
      },
      {
        Sid      = "ReadAppTableStreams"
        Effect   = "Allow"
        Action   = ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator"]
        Resource = local.lambda_api_stream_arns
      },
      {
        Sid    = "ConsumeAndFeedTheWorkQueues"
        Effect = "Allow"
        Action = [
          "sqs:ChangeMessageVisibility",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
          "sqs:ReceiveMessage",
          "sqs:SendMessage",
        ]
        Resource = [for name in sort(keys(local.work_queues)) : module.work_queue[name].queue_arn]
      },
      {
        Sid      = "SendFailedStreamBatchesToTheirDeadLetterQueues"
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = [for table in sort(local.stream_consumer_dlqs) : aws_sqs_queue.stream_dlq[table].arn]
      },
    ]
  })

  lambda_api_environment = merge(
    {
      DEBUG                 = "false"
      APP_ENVIRONMENT       = var.environment
      DYNAMODB_TABLE_PREFIX = local.prefix
      RUN_STARTUP_TASKS     = "false"

      RATE_LIMITS_TABLE = module.dynamodb.table_names["rate-limits"]

      FRONTEND_URL    = local.frontend_url
      ALLOWED_ORIGINS = local.allowed_origins

      WEBBPULSE_OTEL_SAMPLE_RATIO        = var.environment == "production" ? "0.1" : "1.0"
      OTEL_EXPORTER_OTLP_TRACES_ENDPOINT = "https://xray.${var.aws_region}.amazonaws.com/v1/traces"

      APP_SECRETS_ARN = module.app_secrets.arns["app"]

      EMAIL_FROM    = local.email_from
      EMAIL_ENABLED = "true"

      USER_IMAGES_BUCKET = module.user_images_bucket.bucket

      IDENTITY_ISSUER   = local.identity_issuer
      IDENTITY_AUDIENCE = local.identity_audience
      IDENTITY_JWKS_URL = "${local.identity_issuer}/.well-known/jwks.json"
    },
    {
      IDENTITY_ENVIRONMENT       = var.environment
      IDENTITY_PRODUCT_NAME      = "CarModPicker"
      IDENTITY_RP_NAME           = "CarModPicker"
      IDENTITY_SUPPORT_EMAIL     = "support@${local.active_domain}"
      IDENTITY_FRONTEND_BASE_URL = local.frontend_url

      IDENTITY_EMAIL_FROM            = local.email_from
      IDENTITY_SES_CONFIGURATION_SET = module.ses.configuration_set_name

      IDENTITY_REGISTRATION_ENABLED    = "true"
      IDENTITY_REGISTRATION_ATTRIBUTES = jsonencode(["username"])

      IDENTITY_TOTP_CIPHER = "secret"

      IDENTITY_EPHEMERAL_USERS_ENABLED = tostring(var.ephemeral_users_enabled)

      IDENTITY_PASSKEYS_ENABLED      = tostring(var.passkeys_enabled)
      IDENTITY_PASSKEYS_PASSWORDLESS = tostring(var.passkeys_passwordless)

      IDENTITY_WEBAUTHN_ORIGINS = local.identity_webauthn_origins

      IDENTITY_OAUTH_REDIRECT_URIS = local.identity_oauth_redirect_uris
      IDENTITY_GOOGLE_CLIENT_ID    = var.oauth_google_client_id
      IDENTITY_GITHUB_CLIENT_ID    = var.oauth_github_client_id
    },
    module.identity.identity_environment,
  )

  lambda_api_alias = "live"

  lambda_api_worker_timeout = 60

  lambda_api_identity_purge_alias = "identity-purge"

  lambda_api_worker_consumers = [
    "catalog-votes-consumer",
    "admin-price-alerts-consumer",
    "catalog-part-purge-consumer",
    "users-delete-consumer",
    "identity-user-purge",
  ]

  lambda_api_worker_routes = [
    {
      source_arn = module.dynamodb.stream_arns["votes"]
      consumer   = "catalog-votes-consumer"
      alias      = null
    },
    {
      source_arn = module.dynamodb.stream_arns["part_listings"]
      consumer   = "admin-price-alerts-consumer"
      alias      = null
    },
    {
      source_arn = module.dynamodb.stream_arns["parts"]
      consumer   = "catalog-part-purge-consumer"
      alias      = null
    },
    {
      source_arn = module.work_queue["part-purge"].queue_arn
      consumer   = "catalog-part-purge-consumer"
      alias      = null
    },
    {
      source_arn = module.work_queue["user-delete"].queue_arn
      consumer   = "users-delete-consumer"
      alias      = null
    },
    {
      source_arn = module.dynamodb.stream_arns["users"]
      consumer   = "users-delete-consumer"
      alias      = local.lambda_api_alias
    },
    {
      source_arn = module.dynamodb.stream_arns["users"]
      consumer   = "identity-user-purge"
      alias      = local.lambda_api_identity_purge_alias
    },
  ]

  lambda_api_worker_routes_json = jsonencode([
    for route in local.lambda_api_worker_routes :
    merge(
      { source_arn = route.source_arn, consumer = route.consumer },
      route.alias == null ? {} : { alias = route.alias },
    )
  ])

  lambda_api_worker_route_keys = [for route in local.lambda_api_worker_routes : "${route.source_arn} ${coalesce(route.alias, "-")}"]

  lambda_api_worker_route_sources = distinct([for route in local.lambda_api_worker_routes : route.source_arn])

  lambda_api_worker_environment = merge(
    {
      for name in sort(keys(local.work_queues)) :
      "${upper(replace(name, "-", "_"))}_QUEUE_URL" => module.work_queue[name].queue_url
    },
    {
      WORKER_ROUTES              = local.lambda_api_worker_routes_json
      AWS_LWA_PASS_THROUGH_PATH  = "/events"
      AWS_LWA_ERROR_STATUS_CODES = "500-599"
    },
  )
}

variable "lambda_api_bootstrap_artifact" {
  description = "The zip the lambda-api functions are created from, as the python-lambda-zip workflow uploaded it to this account's Platform artifact bucket under lambda/carmodpicker-api/: s3_key is its s3-key output, s3_object_version and source_code_hash the matching outputs. CreateFunction reads the object, so it must already exist before the apply that first sets this. Null, the default, creates no lambda-api resource at all. After the functions exist the module ignores every field here, because the deploy workflow owns the code, so this value never needs changing again."
  type = object({
    s3_key            = string
    s3_object_version = optional(string)
    source_code_hash  = optional(string)
  })
  default = null

  validation {
    condition     = var.lambda_api_bootstrap_artifact == null || can(regex("^lambda/carmodpicker-api/[^/]+\\.zip$", try(var.lambda_api_bootstrap_artifact.s3_key, "")))
    error_message = "lambda_api_bootstrap_artifact.s3_key must be lambda/carmodpicker-api/<content-hash>.zip, the s3-key output of the zip job in deploy-backend.yml."
  }
}

module "lambda_api" {
  count = local.lambda_api_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/lambda-api"
  version = "~> 2.49"

  name = local.prefix

  handler = "run.sh"

  artifact = {
    s3_bucket         = local.lambda_artifact_bucket
    s3_key            = var.lambda_api_bootstrap_artifact.s3_key
    s3_object_version = var.lambda_api_bootstrap_artifact.s3_object_version
    source_code_hash  = var.lambda_api_bootstrap_artifact.source_code_hash
  }

  deploy_artifact_s3_prefix = "lambda/${local.lambda_api_artifact_name}"

  description = "CarModPicker ${var.environment} API"
  memory_size = 1024
  timeout     = 29

  alias_name                     = local.lambda_api_alias
  lambda_permission_statement_id = "AllowHttpApiInvokeLambdaApiLive"

  environment_variables = local.lambda_api_environment

  api_role = {
    secret_arns = [module.app_secrets.arns["app"]]
    inline_policies = {
      tables           = local.lambda_api_tables_policy_json
      user-images      = local.lambda_api_user_images_policy_json
      mail             = local.lambda_api_mail_policy_json
      identity-signing = module.identity.signing_policy_json
    }
  }

  workers = {
    (local.lambda_api_worker_key) = {
      handler               = "run_worker.sh"
      web_adapter           = true
      extra_aliases         = [local.lambda_api_identity_purge_alias]
      memory_size           = 1024
      timeout               = local.lambda_api_worker_timeout
      description           = "CarModPicker ${var.environment} stream and queue worker"
      environment_variables = local.lambda_api_worker_environment
    }
  }

  worker_role = {
    secret_arns = [module.app_secrets.arns["app"]]
    inline_policies = {
      tables = local.lambda_api_tables_policy_json
      events = local.lambda_api_worker_events_policy_json
      mail   = local.lambda_api_mail_policy_json
    }
  }

  tracing_mode = "Active"

  log_retention_days    = 7
  log_format            = "JSON"
  application_log_level = "INFO"
  system_log_level      = "INFO"
}
