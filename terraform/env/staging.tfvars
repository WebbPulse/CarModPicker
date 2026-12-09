bootstrap_image_tag = "sha-857efab3f493c3db079cd52466e86d61a0c34be6"

identity_jwt_mode   = "gate"
domain_jwt_enforced = true

passkeys_enabled      = true
passkeys_passwordless = true

oauth_google_client_id = "181028640516-6i9bt2t6ovg5jf2mhftmsrvsutaffsbd.apps.googleusercontent.com"
oauth_github_client_id = "Ov23lihJXxALtoQvzT6H"

ephemeral_users_enabled = true

lambda_api_bootstrap_artifact = {
  s3_key            = "lambda/carmodpicker-api/bootstrap.zip"
  s3_object_version = "_xTLnYd2DoerBIVpuptg.Yxp1d7x3K3B"
}

lambda_api_event_sources_enabled = true
