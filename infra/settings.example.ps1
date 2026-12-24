# Copy this file to infra\settings.ps1 and edit the copy. Git ignores the copy.
# Load it in every new terminal, from the repo root:
#     . .\infra\settings.ps1
#     . .\infra\helpers.ps1

$env:AWS_DEFAULT_REGION = 'us-east-1'

# Names. The bucket name must be unique across all of AWS.
$env:AML_PREFIX    = 'aml'
$env:AML_BUCKET    = 'aml-pipeline-CHANGE-ME'
$env:AML_DATABASE  = 'aml'
$env:AML_ROLE      = 'aml-glue-role'
$env:AML_WORKGROUP = 'aml'

# Dataset. These dates produced the published results.
$env:AML_DATASET     = 'HI-Medium'
$env:AML_ID_PREFIX   = 'HI-MED-'
$env:AML_TRAIN_START = '2022-09-01'
$env:AML_TRAIN_END   = '2022-09-08'
$env:AML_VAL_START   = '2022-09-11'
$env:AML_VAL_END     = '2022-09-12'
$env:AML_TEST_START  = '2022-09-15'
$env:AML_TEST_END    = '2022-09-16'

# For a cheap trial run, use HI-Small. It is shorter, so it needs earlier dates.
# $env:AML_DATASET     = 'HI-Small'
# $env:AML_ID_PREFIX   = 'HI-SML-'
# $env:AML_TRAIN_END   = '2022-09-05'
# $env:AML_VAL_START   = '2022-09-07'
# $env:AML_VAL_END     = '2022-09-08'
# $env:AML_TEST_START  = '2022-09-10'
# $env:AML_TEST_END    = '2022-09-10'
