from langchain_core.tools import tool
from pydantic import BaseModel, Field

from core.toolResult import toolResult


class AskUserArgs(BaseModel):
    question: str = Field(description="需要向用户确认的问题，应说明分歧点或需要用户决策的内容。")
    options: list[str] = Field(default_factory=list, description="可选的候选项列表；为空时表示只做开放式提问。")


@tool(args_schema=AskUserArgs)
def ask_user(question: str, options: list[str] | None = None) -> toolResult:
    """
    当需求存在歧义、有多种方案需要取舍、或遇到方向性分歧时，主动暂停并向用户提问。

    该工具不会真正执行：调用后由 tool_node 在工具执行前拦截并通过 interrupt 暂停图，
    等待用户回答后答案会作为工具结果返回给你。
    """




    return toolResult(
        success=False,
        error="ask_user 需要由 tool_node 拦截处理，当前未被处理",
        tool_name="ask_user",
    )
