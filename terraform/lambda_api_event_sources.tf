variable "lambda_api_event_sources_enabled" {
  description = "Cut the stream and queue consumers over to the lambda-api worker in one apply. True destroys the four consumer Lambdas' event source mappings, creates one mapping per stream and work queue on the worker's live alias with the same batching, retry and dead letter settings, moves the identity users stream mapping in place onto the worker's identity-purge alias, and raises the work queues' visibility timeout to six times the worker's timeout. False, the default, leaves every consumer exactly as it is. Requires lambda_api_bootstrap_artifact, because the mappings target the worker it creates."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.lambda_api_event_sources_enabled || var.lambda_api_bootstrap_artifact != null
    error_message = "lambda_api_event_sources_enabled needs lambda_api_bootstrap_artifact set: the mappings target the lambda-api worker, which exists only once that artifact is given."
  }
}

locals {
  lambda_api_event_sources_count = var.lambda_api_event_sources_enabled ? 1 : 0

  lambda_api_worker_alias_arn = one([for api in module.lambda_api : api.workers[local.lambda_api_worker_key].alias_arn])

  lambda_api_worker_identity_purge_alias_arn = one([for api in module.lambda_api : api.workers[local.lambda_api_worker_key].extra_alias_arns[local.lambda_api_identity_purge_alias]])

  lambda_api_worker_role_name = one([for api in module.lambda_api : api.workers[local.lambda_api_worker_key].role_name])

  lambda_api_stream_event_sources = {
    for consumer in values(local.lambda_stream_consumers_declared) :
    "${replace(consumer.stream_table, "_", "-")}-stream" => merge(local.stream_consumer_stream_settings, {
      source_arn                 = module.dynamodb.stream_arns[consumer.stream_table]
      starting_position          = "TRIM_HORIZON"
      on_failure_destination_arn = aws_sqs_queue.stream_dlq[consumer.stream_table].arn
    })
  }

  lambda_api_queue_event_sources = {
    for consumer in values(local.lambda_stream_consumers_declared) :
    "${consumer.work_queue}-queue" => merge(local.work_queue_consumer_queue_settings, {
      source_arn                       = module.work_queue[consumer.work_queue].queue_arn
      queue_visibility_timeout_seconds = local.work_queue_visibility_timeout
    }) if consumer.work_queue != null
  }

  lambda_api_event_sources = merge(local.lambda_api_stream_event_sources, local.lambda_api_queue_event_sources)
}

module "lambda_api_event_sources" {
  count = local.lambda_api_event_sources_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/lambda-event-source"
  version = "~> 2.49"

  function_name = local.lambda_api_worker_alias_arn
  role_name     = local.lambda_api_worker_role_name

  function_timeout_seconds = local.lambda_api_worker_timeout

  event_sources = local.lambda_api_event_sources

  depends_on = [module.lambda_stream_consumer]
}

output "lambda_api_event_source_mapping_uuids" {
  description = "UUID of each lambda-api worker event source mapping, keyed by source such as votes-stream or part-purge-queue. Empty until lambda_api_event_sources_enabled is true. Pass one to aws lambda get-event-source-mapping to read its state and LastProcessingResult."
  value       = one(module.lambda_api_event_sources[*].event_source_mapping_uuids)
}
