"""
Structured logging configuration for BLU+ pipeline.
All layers import get_logger() from here for consistent formatting.
"""
import logging
import sys

# Force UTF-8 encoding for stdout on Windows to prevent UnicodeEncodeError with symbols like ✓
if sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

class Iso8601Formatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        import datetime
        dt = datetime.datetime.fromtimestamp(record.created)
        return dt.strftime('%Y-%m-%dT%H:%M:%S')

def get_logger(name: str) -> logging.Logger:
    """
    Return a module-scoped logger with ISO-timestamped console output.
    Call once per module: logger = get_logger(__name__)
    """
    logger = logging.getLogger(name)

    if logger.handlers:
        # Avoid adding duplicate handlers on re-import
        return logger

    logger.setLevel(logging.DEBUG)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.DEBUG)

    formatter = Iso8601Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.propagate = False

    return logger
