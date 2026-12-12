"""Recipe watchdog. Load the S3 stack only for jobs long enough to need renewal."""

import os
import sys
import time


def wait_for_renewal(pid, delay):
    deadline = time.monotonic() + delay
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        time.sleep(min(5, remaining))


def watch(pid, target, lock_id, hours):
    interval = max(1, min(600, hours * 1200))
    delay = interval
    client = None
    while wait_for_renewal(pid, delay):
        from impresso_cookbook.s3_pipeline_support import (
            OwnershipLost,
            build_s3_client,
            renew_wip,
        )

        try:
            if client is None:
                client = build_s3_client()
            if not renew_wip(client, target, lock_id):
                return
            delay = interval
        except OwnershipLost:
            return
        except Exception:
            # Transient network failures cannot authorize a later publication.
            delay = min(interval, 30)


if __name__ == "__main__":
    watch(int(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4]))
