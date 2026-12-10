locals {
  artifacts_account_id = "432410731887"

  shared_base_image_repository_arn = "arn:aws:ecr:us-west-2:${local.artifacts_account_id}:repository/webbpulse/python-lambda-base"

  lambda_domain_function_arns = [
    for domain in sort(local.lambda_domain_names) :
    "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.prefix}-${domain}"
  ]

  lambda_api_deploy_function_arns = flatten([
    for api in module.lambda_api : [
      for name in sort(keys(api.deploy_targets)) :
      "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${name}"
    ]
  ])

  lambda_stream_consumer_function_arns = [
    for name in sort(keys(local.lambda_stream_consumers_declared)) :
    "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.prefix}-${name}"
  ]
}

locals {
  e2e_signing_policy_statements = [
    for statement in [
      {
        sid       = "E2EMintStagingIdentityToken"
        actions   = ["kms:Sign", "kms:GetPublicKey"]
        resources = local.identity_signing_key_arns
      },
    ] : statement if var.environment == "staging"
  ]
}

locals {
  github_subject_prefixes = [
    "repo:WebbPulse/CarModPicker",
    "repo:WebbPulse@185014056/CarModPicker@1034793334",
  ]

  github_deploy_branch = var.environment == "production" ? "main" : "staging"

  github_ci_subjects = flatten([
    for prefix in local.github_subject_prefixes : [
      "${prefix}:pull_request",
      "${prefix}:ref:refs/heads/staging",
      "${prefix}:ref:refs/heads/main",
    ]
  ])

  github_deploy_subjects = flatten([
    for prefix in local.github_subject_prefixes : [
      "${prefix}:environment:${var.environment}",
      "${prefix}:ref:refs/heads/${local.github_deploy_branch}",
    ]
  ])
}

module "github_actions_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.57.0"

  role_name = "${local.prefix}-github-actions-deploy"
  subjects  = local.github_deploy_subjects

  lambda_zip_deploy = local.lambda_api_enabled ? {
    function_arns = local.lambda_api_deploy_function_arns
  } : null

  lambda_image_deploy = {
    function_arns = concat(
      local.lambda_domain_function_arns,
      local.lambda_stream_consumer_function_arns,
    )
    invoke_function_arns = local.lambda_domain_function_arns
  }

  ecr_push = {
    repository_arns      = module.registry.repository_arns_list
    pull_repository_arns = [local.shared_base_image_repository_arn]
  }

  spa_deploy = {
    bucket_arns       = [module.frontend.bucket_arn]
    distribution_arns = [module.frontend.distribution_arn]
  }

  codeartifact_read = {}

  lambda_artifact_upload = {}

  policy_statements = concat(
    [
      {
        actions   = ["logs:FilterLogEvents"]
        resources = ["arn:aws:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/apigateway/${local.prefix}-api:*"]
      },
      {
        sid     = "E2EReadGatewayRoutes"
        actions = ["apigateway:GET"]
        resources = [
          "arn:aws:apigateway:${var.aws_region}::/apis/${module.api.api_id}",
          "arn:aws:apigateway:${var.aws_region}::/apis/${module.api.api_id}/*",
        ]
      },
    ],
    [
      for api in module.lambda_api : {
        sid       = "LambdaApiSmokeInvoke"
        actions   = ["lambda:InvokeFunction"]
        resources = [api.alias_arn]
      }
    ],
    flatten(module.staging_access_gate[*].ci_reader_policy_statements),
    local.e2e_signing_policy_statements,
  )
}

module "github_actions_ci_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.57.0"

  role_name        = "${local.prefix}-github-actions-ci"
  role_description = "Read only CodeArtifact access for pull request CI in WebbPulse/CarModPicker. Deploy permissions live on the separate github-actions-deploy role."

  create_oidc_provider = false
  oidc_provider_arn    = module.github_actions_role.oidc_provider_arn

  subjects = local.github_ci_subjects

  codeartifact_read = {}
}
