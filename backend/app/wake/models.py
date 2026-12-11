from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class GreetingPriority(str, Enum):
    NONE = "none"
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class GreetingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    should_greet: StrictBool
    reason: str = Field(max_length=400)
    greeting_text: str = Field(max_length=500)
    priority: GreetingPriority

    @model_validator(mode="after")
    def check_decision(self):
        if self.should_greet != bool(self.greeting_text.strip()):
            raise ValueError("Greeting text must match the decision")
        return self
