from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import ToolError
from app.config import APP_HOST, APP_PORT
from app.store import DataStore
from app.tools import TOOL_DEFINITIONS, TOOL_HANDLERS

app = FastAPI(title="Alcovia Assistant Tool Layer")
store = DataStore()


class ToolRequest(BaseModel):
    caller_id: str
    role: str
    args: dict[str, Any] = Field(default_factory=dict)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=200,
        content={
            "ok": False,
            "error": {
                "code": "invalid_request",
                "message": f"Invalid request payload: {exc.errors()}",
            },
        },
    )


@app.get("/tools")
def list_tools() -> dict[str, Any]:
    return {"tools": TOOL_DEFINITIONS}


@app.post("/reset")
def reset_state() -> dict[str, Any]:
    store.reset(clear_log=True)
    return {"ok": True, "data": {"reset": True}}


@app.post("/tools/{tool_name}")
def call_tool(tool_name: str, body: ToolRequest) -> dict[str, Any]:
    handler = TOOL_HANDLERS.get(tool_name)
    if not handler:
        return {
            "ok": False,
            "error": {
                "code": "not_found",
                "message": f"Unknown tool '{tool_name}'.",
            },
        }
    try:
        data = handler(store, body.caller_id, body.role, body.args)
        return {"ok": True, "data": data}
    except ToolError as exc:
        return {
            "ok": False,
            "error": {
                "code": exc.code,
                "message": exc.message,
            },
        }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=APP_HOST, port=APP_PORT)
