locals {
  csp_api_origin = local.custom_domain ? "https://api.${local.domain_name}" : "https://*.execute-api.${var.aws_region}.amazonaws.com"

  frontend_viewer_request_handler_js = templatefile("${path.module}/cloudfront_functions/viewer_request.js.tftpl", {
    domain = local.active_domain
  })
}

resource "aws_cloudfront_function" "frontend_viewer_request" {
  count = local.staging_gate_enabled ? 0 : 1

  name    = "${local.prefix}-frontend-uri-rewrite"
  runtime = "cloudfront-js-2.0"
  comment = "www to apex 302 redirect with a marker. Keeps ${local.active_domain} canonical. Rewrites extensionless paths to index.html."
  publish = true
  code    = "${local.frontend_viewer_request_handler_js}\nfunction handler(event) {\n  return appHandler(event);\n}\n"
}

module "frontend" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/spa-frontend"
  version = "2.98.0"

  name                       = "${local.prefix}-frontend"
  origin_access_control_name = "${local.prefix}-frontend-oac"
  origin_id                  = "${local.prefix}-frontend-s3"
  bucket_policy_sid          = "AllowCloudFrontOAC"

  aliases             = local.custom_domain ? [local.domain_name, "www.${local.domain_name}"] : []
  acm_certificate_arn = module.certificate.certificate_arn

  viewer_request_function_arn = one(aws_cloudfront_function.frontend_viewer_request[*].arn)

  origin_request_policy_id = "88a5eaf4-2fd4-4709-b370-b4c650ea3fcf" # CORS-S3Origin

  security_headers = {
    content_security_policy = {
      mode = "enforce"
      script_src = [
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
  to   = module.frontend.aws_cloudfront_function.viewer_request[0]
}

moved {
  from = module.frontend.aws_cloudfront_function.viewer_request[0]
  to   = aws_cloudfront_function.frontend_viewer_request[0]
}
