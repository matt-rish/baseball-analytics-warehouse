#!/usr/bin/env bash
# Create the datasets and the extract bucket for one target. Safe to run again.
#
# Usage: scripts/cloud/bootstrap.sh dev|prod
# Reads GCP_PROJECT_DEV or GCP_PROJECT_PROD from the environment.
set -euo pipefail

case "${1:-}" in
  dev) project="${GCP_PROJECT_DEV:?is not set}" ;;
  prod) project="${GCP_PROJECT_PROD:?is not set}" ;;
  *)
    echo "usage: $0 dev|prod" >&2
    exit 2
    ;;
esac

location="US"
bucket="gs://baw-${project}"

gcloud services enable bigquery.googleapis.com storage.googleapis.com --project="${project}"

for dataset in baw_raw baw_staging baw_intermediate baw_analytics baw_ops; do
  if bq --project_id="${project}" show --dataset "${project}:${dataset}" >/dev/null 2>&1; then
    echo "dataset ${dataset}: exists"
  else
    # bq reports errors on standard output, so keep it visible.
    bq --project_id="${project}" --location="${location}" mk --dataset "${project}:${dataset}" >&2
    echo "dataset ${dataset}: created"
  fi
done

if gcloud storage buckets describe "${bucket}" --project="${project}" >/dev/null 2>&1; then
  echo "bucket ${bucket}: exists"
else
  gcloud storage buckets create "${bucket}" --project="${project}" --location="${location}" \
    --uniform-bucket-level-access --public-access-prevention
  echo "bucket ${bucket}: created"
fi
