from pydantic import BaseModel, ConfigDict, Field

from server.modules.users.schemas import Username


class UserRegister(Username):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(None, max_length=128)


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=512)
    workspace_id: str | None = Field(default=None, min_length=1, max_length=128)
