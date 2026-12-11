"""Entry point for Cloud Run jobs. The jobs reuse the service image and run
`python -m app.jobs <kind> [job_id]`."""

import sys

JOB_KINDS = ("upload", "reset", "sync", "full_scan", "resync")


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in JOB_KINDS:
        print(f"usage: python -m app.jobs {{{'|'.join(JOB_KINDS)}}} [job_id]", file=sys.stderr)
        return 2
    print(f"job '{argv[0]}' is not implemented yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
