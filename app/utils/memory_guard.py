"""
RAM Ceiling Monitor — psutil-based background thread.
Logs CRITICAL and signals the application if RAM >= 4.0 GB ceiling.
"""
import threading
import time
import psutil
import os

from app.config import RAM_CEILING_BYTES, RAM_POLL_INTERVAL
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

# Global flag: set True by the monitor when ceiling is breached
ram_ceiling_breached = threading.Event()


class MemoryGuard(threading.Thread):
    """
    Daemon thread that polls process RSS every RAM_POLL_INTERVAL seconds.
    Sets ram_ceiling_breached Event if limit is exceeded.
    """

    def __init__(self):
        super().__init__(daemon=True, name="MemoryGuard")
        self._stop_event = threading.Event()
        self._process = psutil.Process(os.getpid())

    def stop(self):
        self._stop_event.set()

    def current_rss_bytes(self) -> int:
        """Return current process RSS in bytes."""
        try:
            return self._process.memory_info().rss
        except psutil.NoSuchProcess:
            return 0

    def run(self):
        logger.info(
            "MemoryGuard started — ceiling %.2f GB | poll interval %.1fs",
            RAM_CEILING_BYTES / (1024 ** 3),
            RAM_POLL_INTERVAL,
        )
        while not self._stop_event.is_set():
            rss = self.current_rss_bytes()
            rss_gb = rss / (1024 ** 3)

            if rss >= RAM_CEILING_BYTES:
                logger.critical(
                    "RAM_CEILING_BREACH — current usage %.3f GB exceeds ceiling %.2f GB",
                    rss_gb,
                    RAM_CEILING_BYTES / (1024 ** 3),
                )
                ram_ceiling_breached.set()
            else:
                logger.debug("RAM usage: %.3f GB / %.2f GB", rss_gb, RAM_CEILING_BYTES / (1024 ** 3))

            time.sleep(RAM_POLL_INTERVAL)

        logger.info("MemoryGuard stopped.")


# Singleton instance — started by main.py lifespan
_guard_instance: MemoryGuard | None = None


def start_memory_guard() -> MemoryGuard:
    global _guard_instance
    if _guard_instance is None or not _guard_instance.is_alive():
        _guard_instance = MemoryGuard()
        _guard_instance.start()
    return _guard_instance


def stop_memory_guard():
    global _guard_instance
    if _guard_instance and _guard_instance.is_alive():
        _guard_instance.stop()
        _guard_instance.join(timeout=5)
        _guard_instance = None


def get_current_ram_gb() -> float:
    """Utility: return current process RSS in GB for health endpoint."""
    try:
        proc = psutil.Process(os.getpid())
        return proc.memory_info().rss / (1024 ** 3)
    except Exception:
        return 0.0
