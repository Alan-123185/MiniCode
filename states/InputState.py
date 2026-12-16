from typing import Literal, Optional

from pydantic import BaseModel


class InputState(BaseModel):
    input: str
    mode: Optional[Literal["free_fly", "work", "plan"]] = None
