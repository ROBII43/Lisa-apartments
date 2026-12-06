import logging

from app import run_scheduled_tasks


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = run_scheduled_tasks()
    logging.info(
        "Scheduled task finished: retried=%s monthly_sent=%s archived=%s",
        result["retried"],
        result["monthly_sent"],
        result["archived"],
    )
