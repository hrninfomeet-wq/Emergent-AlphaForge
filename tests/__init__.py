import os

if os.getenv("AF_DISPOSABLE_MONGO_URL"):
    # An explicit integration run uses the real driver before unit-test modules
    # that support dependency-free hosts install their fallback Motor stubs.
    import motor.motor_asyncio


def disposable_mongo_url():
    """Never probe a developer's running database during test discovery."""
    url = os.getenv("AF_DISPOSABLE_MONGO_URL")
    if not url:
        import pytest
        pytest.skip("Set AF_DISPOSABLE_MONGO_URL to run against a disposable MongoDB")
    return url
