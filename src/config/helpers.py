import os


def required_env(key: str) -> str:
    value = os.getenv(key)
    if value is None or not value.strip():
        raise ValueError(f"Required environment variable: {key} is not set.")
    return value
