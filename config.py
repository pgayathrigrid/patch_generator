# awcp-patch-generator/config.py

from dotenv import load_dotenv
import os


class Config:
    def __init__(self):
        load_dotenv()
        self.LLM_API_KEY           = os.getenv("LLM_API_KEY")
        self.LLM_MODEL             = os.getenv("LLM_MODEL", "gemini-2.5-pro")
        self.LLM_BASE_URL          = os.getenv("LLM_BASE_URL")
        self.LLM_PROVIDER          = os.getenv("LLM_PROVIDER", "gemini")
        self.INSTRUMENTATION_TYPE  = os.getenv("INSTRUMENTATION_TYPE", "both")


config = Config()
