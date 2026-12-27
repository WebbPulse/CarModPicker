locals {
  lambda_api_deploy_function_arns = [
    for name in sort(keys(module.lambda_api.deploy_targets)) :
    "arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${name}"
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
  github_repository = {
    owner    = "WebbPulse"
    owner_id = 185014056
    name     = "CarModPicker"
    id       = 1034793334
  }

  github_deploy_branch = var.environment == "production" ? "main" : "staging"
}

module "github_actions_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.95.2"

  role_name = "${local.prefix}-github-actions-deploy"

  repository = merge(local.github_repository, {
    environments = [var.environment]
    branches     = [local.github_deploy_branch]
  })

  lambda_zip_deploy = {
    function_arns = local.lambda_api_deploy_function_arns
  }

  spa_deploy = {
    bucket_arns       = [module.frontend.bucket_arn]
    distribution_arns = [module.frontend.distribution_arn]
  }

  codeartifact_read = {}

  lambda_artifact_upload = {}

  policy_statements = concat(
    module.api.e2e_reader_policy_statements,
    [
      {
        sid       = "LambdaApiSmokeInvoke"
        actions   = ["lambda:InvokeFunction"]
        resources = [module.lambda_api.alias_arn]
      }
    ],
    flatten(module.staging_access_gate[*].ci_reader_policy_statements),
    local.e2e_signing_policy_statements,
  )
}

module "github_actions_ci_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.95.2"

  role_name        = "${local.prefix}-github-actions-ci"
  role_description = "Read only CodeArtifact access for pull request CI in WebbPulse/CarModPicker. Deploy permissions live on the separate github-actions-deploy role."

  create_oidc_provider = false
  oidc_provider_arn    = module.github_actions_role.oidc_provider_arn

  repository = merge(local.github_repository, {
    branches     = ["staging", "main"]
    pull_request = true
  })

  codeartifact_read = {}
}
