locals {
  ses_alerts = {
    Bounce        = "bounced, so it was not delivered"
    Complaint     = "was marked as spam by the person who received it"
    DeliveryDelay = "is delayed, and SES is still trying to deliver it"
  }
}

resource "aws_cloudwatch_event_rule" "ses_alerts" {
  for_each = local.ses_alerts

  name        = "${local.prefix}-ses-alert-${lower(each.key)}"
  description = "${each.key} events for transactional mail, sent to the SES notifications topic as one sentence"

  event_pattern = jsonencode({
    source = ["aws.ses"]
    detail = {
      eventType = [each.key]
      mail = {
        tags = { "ses:configuration-set" = [module.ses.configuration_set_name] }
      }
    }
  })

  tags = { Name = "${local.prefix}-ses-alert-${lower(each.key)}" }
}

resource "aws_cloudwatch_event_target" "ses_alerts" {
  for_each = local.ses_alerts

  rule = aws_cloudwatch_event_rule.ses_alerts[each.key].name
  arn  = aws_sns_topic.ses_notifications.arn

  input_transformer {
    input_paths = {
      time    = "$.time"
      message = "$.detail.mail.messageId"
    }
    input_template = "\"A CarModPicker ${var.environment} email ${each.value} (<time>, SES message <message>).\""
  }

  depends_on = [aws_sns_topic_policy.ses_notifications]
}
