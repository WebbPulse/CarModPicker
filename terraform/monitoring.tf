
locals {
  production_alarms = var.environment == "production"
}

module "alarms" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/api-alarms"
  version = "2.89.0"

  name_prefix         = local.prefix
  notification_emails = ["tyler@webbpulse.com"]

  http_api_id = module.api.api_id

  alarms = {
    api_5xx                  = local.production_alarms
    lambda_account_errors    = local.production_alarms
    lambda_account_throttles = local.production_alarms
  }
}

resource "aws_cloudwatch_metric_alarm" "identity_email_send_failed" {
  alarm_name        = "${local.prefix}-identity-email-send-failed"
  alarm_description = "An identity email (verification, password reset or account notice) could not be sent. Resend and reset answer 200 either way, so this alarm is the only sign. Look for email.send_failed in the API function's log."

  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "failures"
    expression  = "SELECT SUM(IdentityEmailSendFailed) FROM SCHEMA(\"WebbPulse/Email\", Purpose)"
    label       = "IdentityEmailSendFailed"
    period      = 300
    return_data = true
  }

  alarm_actions = local.production_alarms ? [module.alarms.sns_topic_arn] : []
  ok_actions    = local.production_alarms ? [module.alarms.sns_topic_arn] : []
}
