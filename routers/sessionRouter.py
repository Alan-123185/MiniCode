from fastapi import APIRouter, Depends
from core.Result import Result
from service.sessionService import sessionService
from service.dependencies import get_session_service

router = APIRouter()


@router.get("/MiniCode/sessions")
async def list_session(user_id: str, session_service: sessionService = Depends(get_session_service)):
    return Result(response=session_service.list_session(user_id=user_id))


@router.get("/MiniCode/history")
async def get_history(
    session_id: str, session_service: sessionService = Depends(get_session_service)
) -> Result[list[dict]]:
    history_messages = await session_service.get_history(session_id)
    # 按子类序列化 (model_dump), 否则 BaseMessage 基类注解会丢掉 tool_calls / tool_call_id
    return Result(response=[msg.model_dump(mode="json") for msg in history_messages])


@router.post("/MiniCode/deleteChat")
async def delete_chat(session_id: str, session_service: sessionService = Depends(get_session_service)):
    await session_service.delete_chat(session_id)
    return Result.success()
