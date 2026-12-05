"""Validated, side-specific author instructions for exercises."""

from decimal import Decimal
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Answer = Annotated[str, Field(min_length=1, max_length=512)]
Answers = Annotated[list[Answer], Field(max_length=16)]
LACUNA = re.compile(r"\{\{([1-9][0-9]?)\}\}")


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Numeric(Model):
    value: Annotated[Decimal, Field(allow_inf_nan=False, max_digits=36, decimal_places=20)]
    unit: Annotated[str, Field(max_length=40)] = ""
    tolerance: Annotated[Decimal, Field(ge=0, allow_inf_nan=False, max_digits=36, decimal_places=20)] = Decimal(0)
    relative: bool = False


class Cloze(Model):
    prompt: Annotated[str, Field(min_length=1, max_length=4000)]
    answers: Annotated[list[Answers], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def numbered_blanks(self):
        slots = [int(value) for value in LACUNA.findall(self.prompt)]
        if slots != list(range(1, len(self.answers) + 1)) or any(not group for group in self.answers):
            raise ValueError("Mark each blank with {{1}}, {{2}}, etc., in order.")
        return self


class Criterion(Model):
    label: Answer
    points: Annotated[int, Field(ge=1, le=20)]


class Rubric(Model):
    sample: Annotated[str, Field(min_length=1, max_length=4000)]
    criteria: Annotated[list[Criterion], Field(min_length=1, max_length=12)]


class Assessment(Model):
    aliases: Answers = Field(default_factory=list)
    required: Annotated[list[Answer], Field(max_length=12)] = Field(default_factory=list)
    required_aliases: Annotated[list[Answers], Field(max_length=12)] = Field(default_factory=list)
    ordered: bool = False
    choice_all: bool = False
    formula: bool = False
    numeric: Numeric | None = None
    cloze: Cloze | None = None
    rubric: Rubric | None = None

    @model_validator(mode="after")
    def validate_choices(self):
        if self.choice_all and not self.required:
            raise ValueError("Multiple choice requires explicit answers.")
        if self.required_aliases and len(self.required_aliases) != len(self.required):
            raise ValueError("Provide one alias list for each required answer.")
        if any(not value.strip() for value in self.required + self.aliases + [
                alias for group in self.required_aliases for alias in group
        ]):
            raise ValueError("An answer cannot be only whitespace.")
        return self


QuestionType = Literal["choice", "truth", "match", "written", "cloze", "number", "formula", "image",
                           "image-choice", "diagram", "dictation", "open"]
