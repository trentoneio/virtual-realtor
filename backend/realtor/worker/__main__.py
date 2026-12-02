import logging
import signal
import threading

from realtor.config import get_settings
from realtor.db.session import SessionLocal
from realtor.routing.ors import OrsProvider
from realtor.sources.homeharvest import HomeHarvestSource
from realtor.worker import run_loop

logger = logging.getLogger("realtor.worker")


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs full request URLs, and the ORS geocode URL carries the key.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    configure_logging()
    settings = get_settings()
    stop = threading.Event()

    def request_stop(signum, frame) -> None:
        logger.info("signal %s received; stopping after current job", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    source = HomeHarvestSource(settings.listing_request_delay_seconds)
    router = OrsProvider(settings.ors_api_key, settings.ors_base_url)
    logger.info("worker started")
    try:
        run_loop(SessionLocal, source, router, settings, stop)
    finally:
        router.close()
    logger.info("worker stopped")


if __name__ == "__main__":
    main()
