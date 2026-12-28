locals {
  csp_api_origin = local.custom_domain ? "https://api.${local.domain_name}" : "https://*.execute-api.${var.aws_region}.amazonaws.com"
}

module "frontend" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/spa-frontend"
  version = "2.102.0"

  name                       = "${local.prefix}-frontend"
  origin_access_control_name = "${local.prefix}-frontend-oac"
  origin_id                  = "${local.prefix}-frontend-s3"
  bucket_policy_sid          = "AllowCloudFrontOAC"

  aliases             = local.custom_domain ? [local.domain_name, "www.${local.domain_name}"] : []
  acm_certificate_arn = module.certificate.certificate_arn

  viewer_request_function = {
    domain          = local.active_domain
    canonical_host  = "apex"
    redirect_marker = "from_www"
  }

  origin_request_policy_id = "88a5eaf4-2fd4-4709-b370-b4c650ea3fcf" # CORS-S3Origin

  security_headers = {
    content_security_policy = {
      mode = "enforce"
      script_src = [
        "'sha256-GAVenG73EvFsYnVFlMMV83R1mWnDJkVR5KxqjQMl+04='",
        "'sha256-sZ74JUQgeZ+Iaq5vidBOBxmSTBiyZoshbNQK1H7GpU4='",
        "https://accounts.google.com/gsi/client",
        "https://pagead2.googlesyndication.com",
        "https://*.googlesyndication.com",
        "https://*.adtrafficquality.google",
        "https://fundingchoicesmessages.google.com",
      ]
      connect_src = [
        local.csp_api_origin,
        "https://accounts.google.com/gsi/",
        "https://*.google.com",
        "https://*.googlesyndication.com",
        "https://*.doubleclick.net",
        "https://*.adtrafficquality.google",
      ]
      frame_src = [
        "https://accounts.google.com/gsi/",
        "https://*.doubleclick.net",
        "https://*.googlesyndication.com",
        "https://www.google.com",
        "https://*.adtrafficquality.google",
        "https://fundingchoicesmessages.google.com",
      ]
      style_src = ["https://accounts.google.com/gsi/style"]
      img_src   = ["https:", "http:"]
    }
  }

  distribution_tags = { Name = "${local.prefix}-frontend" }

  access_gate = local.staging_gate_enabled ? merge(module.staging_access_gate[0].spa_frontend_access_gate, { login_origin_id = "${local.prefix}-access-gate-login" }) : null

  create_dns_records = local.custom_domain
  zone_id            = module.staging_dns.zone_id
  dns_records = {
    www  = "www.${local.domain_name}"
    apex = local.domain_name
  }
}

moved {
  from = aws_cloudfront_function.frontend_uri_rewrite
  to   = aws_cloudfront_function.frontend_viewer_request
}

moved {
  from = aws_cloudfront_function.frontend_viewer_request[0]
  to   = module.frontend.aws_cloudfront_function.viewer_request[0]
}
