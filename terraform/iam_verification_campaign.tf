locals {
  verification_campaign_branch = var.environment == "production" ? "main" : "staging"

  verification_campaign_workflow_ref = join("", [
    "${local.github_repository.owner}/${local.github_repository.name}",
    "/.github/workflows/verification-campaign.yml@refs/heads/${local.verification_campaign_branch}",
  ])

  verification_campaign_subject = join(":", [
    "repo",
    "${local.github_repository.owner}@${local.github_repository.owner_id}/${local.github_repository.name}@${local.github_repository.id}",
    "environment",
    var.environment,
  ])
}

resource "aws_iam_role" "verification_campaign" {
  name                 = "${local.prefix}-verification-campaign"
  description          = "Runs the CAR-184 verification email campaign from verification-campaign.yml only. Temporary: removed after the campaign."
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyTheCampaignWorkflowInItsEnvironment"
      Effect    = "Allow"
      Principal = { Federated = module.github_actions_role.oidc_provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud"              = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub"              = local.verification_campaign_subject
          "token.actions.githubusercontent.com:job_workflow_ref" = local.verification_campaign_workflow_ref
        }
      }
    }]
  })

  tags = { Name = "${local.prefix}-verification-campaign" }
}

resource "aws_iam_role_policy" "verification_campaign" {
  name = "verification-campaign"
  role = aws_iam_role.verification_campaign.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ScanAndClaimUsers"
        Effect   = "Allow"
        Action   = ["dynamodb:Scan", "dynamodb:UpdateItem"]
        Resource = [module.dynamodb.table_arns["users"]]
      },
      {
        Sid      = "ReadPasswordCredentials"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem"]
        Resource = [module.identity.table_arns["credentials"]]
      },
      {
        Sid      = "StoreVerificationTokens"
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem"]
        Resource = [module.identity.table_arns["identity-tokens"]]
      },
      {
        Sid    = "SendFromTheTransactionalAddress"
        Effect = "Allow"
        Action = ["ses:SendEmail"]
        Resource = [
          module.ses.identity_arn,
          module.ses.configuration_set_arn,
        ]
        Condition = { StringEquals = { "ses:FromAddress" = local.email_from } }
      },
      {
        Sid    = "ReadIssuedLinksAndSendOutcomes"
        Effect = "Allow"
        Action = ["logs:FilterLogEvents"]
        Resource = [
          "${module.lambda_api.log_group_arn}:*",
          "${aws_cloudwatch_log_group.ses_outcomes.arn}:*",
        ]
      },
      {
        Sid      = "ReadAccountStateWithoutResourceScoping"
        Effect   = "Allow"
        Action   = ["logs:DescribeLogGroups", "ses:GetAccount", "ses:ListSuppressedDestinations"]
        Resource = ["*"]
      },
    ]
  })
}
