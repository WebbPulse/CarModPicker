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

  dead_letter_config {
    arn = aws_sqs_queue.ses_alerts_dlq.arn
  }

  depends_on = [aws_sns_topic_policy.ses_notifications, aws_sqs_queue_policy.ses_alerts_dlq]
}

resource "aws_sqs_queue" "ses_alerts_dlq" {
  name = "${local.prefix}-ses-alerts-dlq"

  sqs_managed_sse_enabled   = true
  message_retention_seconds = 345600

  tags = { Name = "${local.prefix}-ses-alerts-dlq" }
}

resource "aws_sqs_queue_policy" "ses_alerts_dlq" {
  queue_url = aws_sqs_queue.ses_alerts_dlq.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowEventBridgeDeadLetters"
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.ses_alerts_dlq.arn
      Condition = {
        ArnEquals = { "aws:SourceArn" = [for rule in aws_cloudwatch_event_rule.ses_alerts : rule.arn] }
      }
    }]
  })
}

resource "aws_cloudwatch_metric_alarm" "ses_alerts_undelivered" {
  count = local.production_alarms ? 1 : 0

  alarm_name        = "${local.prefix}-ses-alerts-undelivered"
  alarm_description = "An email bounce, complaint or delay alert could not be delivered. The event is in the ${aws_sqs_queue.ses_alerts_dlq.name} queue."

  namespace   = "AWS/SQS"
  metric_name = "ApproximateNumberOfMessagesVisible"
  dimensions  = { QueueName = aws_sqs_queue.ses_alerts_dlq.name }

  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  alarm_actions = [module.alarms.sns_topic_arn]

  tags = { Name = "${local.prefix}-ses-alerts-undelivered" }
}
