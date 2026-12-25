# Copy this file to infra/settings.sh and edit the copy. Git ignores the copy.
# Load both files in every new terminal, from the repo root:
#     source infra/settings.sh
#     source infra/helpers.sh

export AWS_DEFAULT_REGION=us-east-1

# The bucket name must be unique across all of AWS. Use a new bucket and database,
# because the pipeline deletes and replaces files in them.
export AML_PREFIX=aml
export AML_BUCKET=aml-pipeline-CHANGE-ME
export AML_DATABASE=aml
# AWS's own Glue policy only lets you use roles whose names start with AWSGlueServiceRole.
export AML_ROLE=AWSGlueServiceRole-aml
export AML_WORKGROUP=aml

# HI-Small is for a cheap trial run. HI-Medium is the dataset behind the results in this repo.
export AML_DATASET=HI-Small

if [ "$AML_DATASET" = HI-Medium ]; then
  export AML_ID_PREFIX=HI-MED-
  export AML_TRAIN_START=2022-09-01
  export AML_TRAIN_END=2022-09-08
  export AML_VAL_START=2022-09-11
  export AML_VAL_END=2022-09-12
  export AML_TEST_START=2022-09-15
  export AML_TEST_END=2022-09-16
else
  # HI-Small covers fewer days.
  export AML_ID_PREFIX=HI-SML-
  export AML_TRAIN_START=2022-09-01
  export AML_TRAIN_END=2022-09-05
  export AML_VAL_START=2022-09-07
  export AML_VAL_END=2022-09-08
  export AML_TEST_START=2022-09-10
  export AML_TEST_END=2022-09-10
fi
