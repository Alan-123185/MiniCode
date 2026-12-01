from pydantic import BaseModel, Field
from typing import Optional, Annotated, Literal
from langgraph.graph.message import add_messages
import operator
from core.AgentResult import AgentResult
from states.SummaryState import summaryState


# 自定义合并字典的 Reducer
def merge_dicts(a: dict, b: dict) -> dict:
    return {**a, **b}


class OverAllState(BaseModel):  # 注意这里继承 BaseModel
    # 继承 messages 需要手动写出来（或继承 MessagesState 但用 Pydantic 重写）
    messages: Annotated[list, add_messages] = []  # 手动实现 MessagesState 功能

    input: str = ""  # 给默认空串，防止 KeyError

    # 累加器
    steps: Annotated[list[str], operator.add] = []
    total_tokens: Annotated[int, operator.add] = 0

    # 结果字段
    agentResult: Optional[AgentResult] = None  # 如果有 AgentResult 类型，正常导入即可

    # 统计字段 - 使用自定义 Reducer 合并
    tool_call_count: Annotated[dict[str, int], merge_dicts] = {}

    # 摘要与窗口（只保留一份消息，不再冗余）
    summary_state: str = ""  # 摘要正文，自然语言文本
    last_summary_pos: int = 0  # 游标，用默认覆盖即可

    mode:Literal["free_fly","work","plan"] = "free_fly"    #注意，这里为了评测方便，mode 直接写死为 free_fly，后续可以改成动态选择