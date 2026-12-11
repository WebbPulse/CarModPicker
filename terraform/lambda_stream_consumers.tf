locals {
  lambda_stream_consumers_declared = {
    catalog-votes-consumer = {
      stream_table = "votes"
      work_queue   = null
    }

    admin-price-alerts-consumer = {
      stream_table = "part_listings"
      work_queue   = null
    }

    catalog-part-purge-consumer = {
      stream_table = "parts"
      work_queue   = "part-purge"
    }

    users-delete-consumer = {
      stream_table = "users"
      work_queue   = "user-delete"
    }
  }

  stream_consumer_stream_settings = {
    batch_size                         = 100
    maximum_batching_window_in_seconds = 5
    bisect_batch_on_function_error     = true
    maximum_retry_attempts             = 2
    maximum_record_age_in_seconds      = 3600
  }

  work_queue_consumer_queue_settings = {
    batch_size                         = 10
    maximum_batching_window_in_seconds = 0
    maximum_concurrency                = 2
  }
}
