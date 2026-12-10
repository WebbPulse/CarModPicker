aws_region = "us-west-2"

bootstrap_image_digests = {
  "media"       = "sha256:af80fa39bf4c21dbc362cbf2a0ef96a037e535c2664a7b1aa32ef96b56154ba3"
  "build-logs"  = "sha256:e5326ac1615fcccbe54a4978c0c9e6ca453f11176650fc0b99125f59e118e9f6"
  "moderation"  = "sha256:9c99cbcfaeafc947a3c4db05c52b50e4d237a0d308bd8cf9cb425da2a039d0be"
  "vehicles"    = "sha256:885f54ca815b6b54fd410e5fe9f1f4a3b8682d5b43200511c879956d5b7f8b2a"
  "admin"       = "sha256:affbf24f7d00a156186af33e4adf46a195cf692316e5026eed7accaf77b0bc0f"
  "build-lists" = "sha256:059ab68d00e67d2c9ff187dedd6a04febc6deda10bde72bac3c0730446d33e67"
  "identity"    = "sha256:a1cc7d25c67cbc0ff823df2123f7e3b1446781ae342cc8b6003c44120f49fc43"
  "catalog"     = "sha256:e3fb4ab04fe86f0499dc7325e397e604da461781f4f4008d0dedaf56103f8e35"
  "users"       = "sha256:37f06ffd9f22ef1555f1dfd8239e50ff670e2e004561e57e63ffa378d2ff736c"
}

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
