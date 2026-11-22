import sys

from loguru import logger

logger.remove()  # Remove the default logger

# console sink (std output for docker and terminal)
logger.add(
    sys.stdout,
    colorize=True,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level:<8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> -<level>{message}</level>",
    level="INFO",
    backtrace=False,
    diagnose=False,
)

# file sink (for persistent logs, local debugging, kept in 3 days, rotated at 10 MB)
logger.add(
    "logs/app.log",
    rotation="10 MB",
    retention="3 days",
    compression="zip",
    level="DEBUG",
    backtrace=False,
    diagnose=False,
)
