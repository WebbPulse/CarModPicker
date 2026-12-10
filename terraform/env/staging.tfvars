bootstrap_image_digests = {
  "media"       = "sha256:1cb9b7d0c56f5e0fb9fa0ff501449bd640974fc1e2bcdb219ae9fe9b2e48b93c"
  "build-logs"  = "sha256:2632d7184acc5297b005fe1f571619e1f95ecdd791145540efbff58d9eb6a22d"
  "moderation"  = "sha256:0d49504d37d79d2212ad3d8e9222d15681fc07d9626dbdaf497a4c1a6c814a5c"
  "vehicles"    = "sha256:cf6300a33d12054a06ded8dfcd45043f84ed7ab1b1aa7fba089e1e6f98af220a"
  "admin"       = "sha256:71b5405492fa8c3c35e590c709f340a7f6aafd794f634b393500d3addf0cfc77"
  "build-lists" = "sha256:c4046130dc4c241e9d4c659723d447bb16b4e05c2e642b86b3ab7dc97f98ebe3"
  "identity"    = "sha256:a13bb386a3fca781b713fd4c1942612c82fd0f0868607b15c0d5de74d993406b"
  "catalog"     = "sha256:77596ac34f38d890a3a0c33afccb1988128d9ed97745b955c87aeda93a14d8bd"
  "users"       = "sha256:3e62602d132aa6ca2326365d4f44a4a280c47ca62e3d26738b53a824d9a83da6"
}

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
