from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from config.data import settings
from config.modelConfig import model_config
from core.toolResult import toolResult
from prompt.subAgent.search_agent_prompt import SEARCH_AGENT_PROMPT
from tools.file_read import code_outline, readfile, listfiles
from tools.file_search import search_code_by_keyword, search_file_by_keyword

tools_for_sub = [readfile, listfiles, search_code_by_keyword, search_file_by_keyword, code_outline]
"""子代理工具定义。

该模块提供一个只读的代码探索型子代理，用于在主代理无法直接深挖代码时，
执行搜索、定位和依赖分析等任务，并将结果以工具调用的形式返回。
"""


class searchSubAgentTask(BaseModel):
    """子代理任务参数模型。
    该模型定义了探索型子代理所需的最小输入信息，包括任务目标、背景信息、
    关注范围、约束条件以及期望输出，以便在 LangChain 工具调用中进行参数校验。
    """

    mission: str = Field(..., description="子代理的目标或任务描述")
    background: str | None = Field(None, description="子代理所需要的上下文信息，可选")
    scope: list[str] | None = Field(None, description="子代理应该重点关注的领域或方面，可选")
    constraints: list[str] | None = Field(default_factory=list, description="子代理需要遵守的约束条件列表")
    expected_output: str | None = Field(None, description="子代理预期的输出格式或结果，可选")



"""
11.25
子代理工具可以进行适当增强
"""
@tool(args_schema=searchSubAgentTask)
async def search_sub_agent(
    config: RunnableConfig,
    mission: str,
    background: str | None = None,
    scope: list[str] | None = None,
    constraints: list[str] | None = None,
    expected_output: str | None = None,
) -> toolResult:
    """
    创建并执行一个只读的代码探索型子代理，该工具会根据主代理提供的任务描述、
    背景、范围、约束和输出要求， 构造一个以代码搜索与定位为核心的子代理，
    执行针对仓库和代码依赖的只读分析，这样，能够大幅度缓解你的上下文压力，
    让你专注于高层次的任务规划和决策，而无需直接处理大量代码细节。

    【使用场景】：
    - 需要理解项目结构、模块依赖、调用关系或数据流时。
    - 当任务可以按模块/目录切分、且每个部分需要读大量文件时，
    - 需要在不修改代码的前提下，对仓库进行只读探索和事实收集时。
    - 当主代理无法仅凭现有上下文回答与代码位置、依赖或实现细节相关的问题时。
    Return:
        子代理的执行结果，通常包含与任务相关的代码位置、符号信息、依赖关系或分析结论。
    """

    # 这里可以添加子代理的处理逻辑
    model = model_config["value"]
    #增加中间件 防止上下文爆炸导致子代理工具无法正常工作
    sub_agent = create_agent(
        model=model,
        tools=tools_for_sub,
        system_prompt="你是代码探索子代理，为主代理工作，仅执行只读操作，负责搜索、定位与依赖分析。不得修改代码，不得输出搜索过程，不得编造路径、行号或符号。",
        middleware=[
            SummarizationMiddleware(
                model=model,
                trigger=("tokens", 75_000),
                keep=("tokens", 20_000),
                trim_tokens_to_summarize=55_000,
            )
        ],
    )
    user_msg = SEARCH_AGENT_PROMPT.format(
        mission=mission,
        background=background or "无",
        scope=", ".join(scope) if scope else "无",
        constraints=", ".join(constraints) if constraints else "无",
        expected_output=expected_output or "无",
    )
    result = await sub_agent.ainvoke({"messages": [{"role": "user", "content": user_msg}]},
                                     config={**config, "recursion_limit":settings.SUB_AGENT_MAX_RECURSION_LIMIT}
                                     )    #解除步数限制

    return toolResult(
        success=True,
        message="子代理 search_sub_agent 执行成功",
        content=result["messages"][-1].content,
        tool_name="search_sub_agent",
    )
