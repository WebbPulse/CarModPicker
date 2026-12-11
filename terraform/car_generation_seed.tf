locals {
  car_generation_seed_directory = "${path.module}/../backend/app/common/seeds/car_generations_seed"

  car_generation_seed_data_sha256 = sha256(join("", [
    for name in sort(fileset(local.car_generation_seed_directory, "*.json")) :
    "${name}\t${filesha256("${local.car_generation_seed_directory}/${name}")}\n"
  ]))

  car_generation_seed_code_sha256 = sha256(join("", [
    for name in ["car_generations.py", "car_generations_data.py", "init_cars.py"] :
    "${name}\t${filesha256("${path.module}/../backend/app/common/seeds/${name}")}\n"
  ]))
}

moved {
  from = aws_lambda_invocation.car_generation_seed[0]
  to   = aws_lambda_invocation.car_generation_seed
}

resource "aws_lambda_invocation" "car_generation_seed" {
  function_name = module.lambda_api.workers[local.lambda_api_worker_key].function_name
  qualifier     = local.lambda_api_alias

  input = jsonencode({
    task             = "seed-car-generations"
    seed_data_sha256 = local.car_generation_seed_data_sha256
  })

  triggers = {
    seed_code_sha256 = local.car_generation_seed_code_sha256
  }

  depends_on = [module.lambda_api]
}

output "car_generation_seed_data_sha256" {
  description = "SHA-256 of the car generation seed data the last apply asked the lambda-api worker to seed, computed the way app.common.seeds.car_generations.seed_data_sha256 computes it. The worker refuses a seed task whose digest differs from the data it was deployed with, so a mismatch fails the apply until the matching code is deployed."
  value       = local.car_generation_seed_data_sha256
}
