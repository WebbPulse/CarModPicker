locals {
  ses_outcome_sets = merge(
    { transactional = module.ses.configuration_set_name },
    { for name, set in aws_sesv2_configuration_set.simulator : name => set.configuration_set_name },
  )
}

resource "aws_sesv2_configuration_set" "simulator" {
  for_each = var.environment == "staging" ? toset(["simulator"]) : toset([])

  configuration_set_name = "${local.project}-${each.key}"

  delivery_options {}

  tags = { Name = "${local.prefix}-${each.key}" }
}

resource "aws_sesv2_configuration_set_event_destination" "outcomes" {
  for_each = toset(var.environment == "staging" ? ["transactional", "simulator"] : ["transactional"])

  configuration_set_name = local.ses_outcome_sets[each.key]
  event_destination_name = "eventbridge-outcomes"

  event_destination {
    enabled              = true
    matching_event_types = ["DELIVERY", "BOUNCE", "COMPLAINT", "REJECT", "DELIVERY_DELAY"]

    event_bridge_destination {
      event_bus_arn = "arn:aws:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:event-bus/default"
    }
  }
}

resource "aws_cloudwatch_event_rule" "ses_outcomes" {
  for_each = aws_sesv2_configuration_set_event_destination.outcomes

  name        = "${local.prefix}-ses-outcomes-${each.key}"
  description = "Delivery, bounce, complaint and reject events that SES tagged with the ${each.key} configuration set"

  event_pattern = jsonencode({
    source = ["aws.ses"]
    detail = {
      eventType = ["Delivery", "Bounce", "Complaint", "Reject"]
      mail = {
        tags = { "ses:configuration-set" = [each.value.configuration_set_name] }
      }
    }
  })

  tags = { Name = "${local.prefix}-ses-outcomes-${each.key}" }
}

resource "aws_cloudwatch_event_target" "ses_outcomes" {
  for_each = aws_sesv2_configuration_set_event_destination.outcomes

  rule = aws_cloudwatch_event_rule.ses_outcomes[each.key].name
  arn  = aws_cloudwatch_log_group.ses_outcomes.arn

  input_transformer {
    input_paths = {
      time    = "$.time"
      type    = "$.detail.eventType"
      message = "$.detail.mail.messageId"
    }
    input_template = "{\"timestamp\": \"<time>\", \"message\": \"<type> <message> ${each.value.configuration_set_name}\"}"
  }

  depends_on = [aws_cloudwatch_log_resource_policy.ses_outcomes]
}

resource "aws_cloudwatch_log_group" "ses_outcomes" {
  name              = "/aws/events/${local.prefix}-ses-outcomes"
  retention_in_days = 30

  tags = { Name = "${local.prefix}-ses-outcomes" }
}

resource "aws_cloudwatch_log_resource_policy" "ses_outcomes" {
  policy_name = "${local.prefix}-ses-outcomes"

  policy_document = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowEventBridgeCreateStream"
        Effect    = "Allow"
        Principal = { Service = ["events.amazonaws.com", "delivery.logs.amazonaws.com"] }
        Action    = "logs:CreateLogStream"
        Resource  = "${aws_cloudwatch_log_group.ses_outcomes.arn}:*"
      },
      {
        Sid       = "AllowEventBridgePutEvents"
        Effect    = "Allow"
        Principal = { Service = ["events.amazonaws.com", "delivery.logs.amazonaws.com"] }
        Action    = "logs:PutLogEvents"
        Resource  = "${aws_cloudwatch_log_group.ses_outcomes.arn}:*:*"
        Condition = { ArnEquals = { "aws:SourceArn" = [for rule in aws_cloudwatch_event_rule.ses_outcomes : rule.arn] } }
      },
    ]
  })
}
