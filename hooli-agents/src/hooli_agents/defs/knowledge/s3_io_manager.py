import os

import dagster as dg
from dagster_aws.s3 import S3PickleIOManager, S3Resource


@dg.definitions
def defs() -> dg.Definitions:
    # Asset outputs (crawled pages, agent results) must survive pod restarts and be readable from any pod.
    return dg.Definitions(
        resources={
            "io_manager": S3PickleIOManager(
                s3_resource=S3Resource(region_name="us-west-2"),
                s3_bucket=os.environ.get("AWS_S3_BUCKET", "hooli-demo"),
                s3_prefix="dagster-assets",
            )
        }
    )
