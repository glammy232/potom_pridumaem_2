"""Bounded invalid model output for the server-owned repair loop."""
from pydantic import ValidationError

class InvalidAiResponse(ValueError):
    def __init__(self, validation_error: ValidationError | ValueError, raw_output: str):
        super().__init__('AI response does not match the shared schema')
        self.validation_error = validation_error
        self.raw_output = raw_output[:4000]
