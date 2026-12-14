import os

from config.helpers import required_env


class Config:
    def __init__(
        self, openrouter_api_key: str, model: str, origin: str = "https://openrouter.ai"
    ):
        self.openrouter_api_key = openrouter_api_key
        self.model = model
        if origin not in {
            "https://openrouter.ai",
            "https://eu.openrouter.ai",
            "https://us.openrouter.ai",
        }:
            raise ValueError("OPENROUTER_API_ORIGIN must be an OpenRouter origin")
        self.origin = origin


def load_config() -> Config:
    return Config(
        openrouter_api_key=required_env("OPENROUTER_API_KEY"),
        model=os.getenv("OPENROUTER_MODEL", "bytedance/seedance-2.5"),
        origin=os.getenv("OPENROUTER_API_ORIGIN", "https://openrouter.ai"),
    )
