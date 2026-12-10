import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema
from .api import UniTicketAPI

class TaxpayerData(BaseModel):
    model_config = ConfigDict(frozen=True)
    taxpayer_id: str = Field(description="The user's Italian tax code (codice fiscale)")
    date: str = Field(description="Date of birth")
    gender: Literal["male", "female"]
    province: str = Field(description="Birth province (provincia di nascita) abbreviation, or EE for a birthplace outside Italy.")
    city: str | None = Field(description="Municipality of birth (comune di nascita); null for a birthplace outside Italy.")
    country: str = Field(description="Country of birth")


class UserContext(BaseModel):
    model_config = ConfigDict(frozen=True)
    first_name: str
    last_name: str
    email: str
    identifier: int | None = Field(description="University registration number (matricola) of the student or employee; null when unavailable.")
    is_employee: bool = Field(description="Whether the user is a university employee.")
    taxpayer_data: TaxpayerData | None = Field(default=None, description="Personal and birth information decoded from the user's Italian tax code.")

    def as_context(self) -> str:
        data = self.model_dump(mode="json")
        return json.dumps({
            name: {
                "value": value,
                "description": type(self).model_fields[name].description, # <-- Description will be passed to the agent, to help him understand che .... sono sti campi.
            } if type(self).model_fields[name].description is not None else value
            for name, value in data.items()
        }, ensure_ascii=False, indent=2)


class ConversationContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True, validate_default=True)

    uniticket: SkipJsonSchema[UniTicketAPI] # Il client serve a runtime, ma non è rappresentabile nello schema JSON per LangGraph.
    user: UserContext
    category_id: int | None = None