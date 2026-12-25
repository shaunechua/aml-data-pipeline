# Copy this file to infra\settings.ps1 and edit the copy. Git ignores the copy.
# Load it in every new terminal, from the repo root:
#     . .\infra\settings.ps1
#     . .\infra\helpers.ps1

$env:AWS_DEFAULT_REGION = 'us-east-1'

# Names. The bucket name must be unique across all of AWS. Use a new bucket and database,
# because the pipeline deletes and replaces files in them.
$env:AML_PREFIX    = 'aml'
$env:AML_BUCKET    = 'aml-pipeline-CHANGE-ME'
$env:AML_DATABASE  = 'aml'
# AWS's own Glue policy only lets you use roles whose names start with AWSGlueServiceRole.
$env:AML_ROLE      = 'AWSGlueServiceRole-aml'
$env:AML_WORKGROUP = 'aml'

# HI-Small is for a cheap trial run. HI-Medium is the dataset behind the results in this repo.
$env:AML_DATASET = 'HI-Small'

if ($env:AML_DATASET -eq 'HI-Medium') {
    $env:AML_ID_PREFIX   = 'HI-MED-'
    $env:AML_TRAIN_START = '2022-09-01'
    $env:AML_TRAIN_END   = '2022-09-08'
    $env:AML_VAL_START   = '2022-09-11'
    $env:AML_VAL_END     = '2022-09-12'
    $env:AML_TEST_START  = '2022-09-15'
    $env:AML_TEST_END    = '2022-09-16'
} else {
    # HI-Small covers fewer days.
    $env:AML_ID_PREFIX   = 'HI-SML-'
    $env:AML_TRAIN_START = '2022-09-01'
    $env:AML_TRAIN_END   = '2022-09-05'
    $env:AML_VAL_START   = '2022-09-07'
    $env:AML_VAL_END     = '2022-09-08'
    $env:AML_TEST_START  = '2022-09-10'
    $env:AML_TEST_END    = '2022-09-10'
}
