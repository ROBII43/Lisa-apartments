import logging

from app import run_scheduled_tasks_with_lock


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = run_scheduled_tasks_with_lock()
    if result is None:
        logging.info("Scheduled task skipped; another runner holds the lock.")
        raise SystemExit(0)
    logging.info(
        "Scheduled task finished: retried=%s monthly_sent=%s archived=%s",
        result["retried"],
        result["monthly_sent"],
        result["archived"],
    )
