aws_region = "us-west-2"

bootstrap_image_tag = "sha-f4b02079febbd09577ac7988edec4949632e3ec4"

identity_jwt_mode   = "native"
domain_jwt_enforced = true

passkeys_enabled      = true
passkeys_passwordless = true

oauth_google_client_id = "1073035138993-ogc44avds27kkkevo9tb5uc3lf3h9lhl.apps.googleusercontent.com"
oauth_github_client_id = "Ov23liSainJAcOqlDWvF"

adopt_spans_log_group = true

lambda_api_bootstrap_artifact = {
  s3_key = "lambda/carmodpicker-api/bootstrap.zip"
}

lambda_api_event_sources_enabled = true
