
locals {
  lambda_domain_names = [
    "media",
    "build-logs",
    "moderation",
    "vehicles",
    "admin",
    "build-lists",
    "identity",
    "catalog",
    "users",
  ]
}

module "registry" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/ecr-repository"
  version = "2.69.0"

  name_prefix = local.prefix

  keep_last_tagged_images = 3

  force_delete = true

  repositories = { for domain in local.lambda_domain_names : domain => {} }
}
