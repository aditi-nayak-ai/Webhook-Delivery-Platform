"""Local-only settings overlay for controlled load tests.

Use only with the benchmark compose file. It raises the DRF user throttle so
500/1,000-request runs are not dominated by the normal 120/minute API limit.
Do not use this settings module in production.
"""
from .settings import *

REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {"user": "6000/minute"},
}
