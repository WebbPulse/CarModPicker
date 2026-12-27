module "ses" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/ses-identity"
  version = "2.89.0"

  configuration_set_name = "carmodpicker-transactional"

  domain           = local.custom_domain ? local.domain_name : null
  sender_address   = local.custom_domain ? null : local.email_from
  mail_from_domain = local.custom_domain ? "bounce.${local.domain_name}" : null

  dkim_records_zone_id     = local.custom_domain ? module.staging_dns.zone_id : null
  create_dkim_records      = local.custom_domain
  dkim_record_ttl          = 60
  dmarc_record             = local.custom_domain ? "v=DMARC1; p=none;" : null
  dmarc_record_ttl         = 60
  create_mail_from_records = local.custom_domain

  vdm_options_enabled           = true
  manage_account_vdm_attributes = true

  notification_topic_arn = aws_sns_topic.ses_notifications.arn

  verified_recipients = try(module.config.values.ses_verified_recipients, [])

  tags           = { Name = "${local.prefix}-transactional" }
  recipient_tags = { Name = "${local.prefix}-ses-recipient" }
}

moved {
  from = aws_sesv2_configuration_set.transactional
  to   = module.ses.aws_sesv2_configuration_set.this
}

moved {
  from = aws_sesv2_email_identity.domain[0]
  to   = module.ses.aws_sesv2_email_identity.domain[0]
}

moved {
  from = aws_sesv2_email_identity.sender[0]
  to   = module.ses.aws_sesv2_email_identity.sender[0]
}

moved {
  from = aws_sesv2_email_identity_mail_from_attributes.domain[0]
  to   = module.ses.aws_sesv2_email_identity_mail_from_attributes.domain[0]
}

moved {
  from = aws_sesv2_email_identity_feedback_attributes.domain[0]
  to   = module.ses.aws_sesv2_email_identity_feedback_attributes.domain[0]
}

moved {
  from = aws_sesv2_configuration_set_event_destination.sns
  to   = module.ses.aws_sesv2_configuration_set_event_destination.notifications[0]
}

moved {
  from = aws_sesv2_account_vdm_attributes.main
  to   = module.ses.aws_sesv2_account_vdm_attributes.this[0]
}

moved {
  from = aws_sesv2_email_identity.recipient
  to   = module.ses.aws_sesv2_email_identity.recipient
}

moved {
  from = aws_route53_record.ses_mail_from_mx[0]
  to   = module.ses.aws_route53_record.mail_from_mx[0]
}

moved {
  from = aws_route53_record.ses_mail_from_spf[0]
  to   = module.ses.aws_route53_record.mail_from_spf[0]
}

moved {
  from = aws_route53_record.ses_dkim
  to   = module.ses.aws_route53_record.dkim
}

moved {
  from = aws_route53_record.dmarc
  to   = module.ses.aws_route53_record.dmarc
}

resource "aws_sns_topic" "ses_notifications" {
  name = "${local.prefix}-ses-notifications"
  tags = { Name = "${local.prefix}-ses-notifications" }
}

resource "aws_sns_topic_policy" "ses_notifications" {
  arn = aws_sns_topic.ses_notifications.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowSESPublish"
      Effect    = "Allow"
      Principal = { Service = "ses.amazonaws.com" }
      Action    = "SNS:Publish"
      Resource  = aws_sns_topic.ses_notifications.arn
      Condition = {
        StringEquals = { "AWS:SourceAccount" = data.aws_caller_identity.current.account_id }
      }
    }]
  })
}

resource "aws_sns_topic_subscription" "ses_email" {
  count = var.environment == "production" ? 1 : 0

  topic_arn = aws_sns_topic.ses_notifications.arn
  protocol  = "email"
  endpoint  = "tyler@webbpulse.com"
}

moved {
  from = aws_sns_topic_subscription.ses_email
  to   = aws_sns_topic_subscription.ses_email[0]
}
