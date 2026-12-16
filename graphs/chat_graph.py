import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from loguru import logger
from mapper.database import DataBase
from mapper.modelMapper import modelMapper
from nodes.degradeNode import degrade_node
from nodes.summeraizeConditionNode import summerize_condition_node
from nodes.summerizeNode import summerize_node
from nodes.toolConditionNode import tool_condition_node
from nodes.inputNode import input_node
from nodes.llmNode import llm_node
from nodes.outputNode import output_node
from nodes.toolNode import tool_node
from service.modelService import modelService
from states.InputState import InputState
from states.OverallState import OverAllState
from states.outputState import OutputState
from utils.filePathTools import data_dir
from fastapi import Request, FastAPI

# 2. 定义图结构 (这部分保持你原来的逻辑不变)
builder = StateGraph(state_schema=OverAllState, input_schema=InputState, output_schema=OutputState)
builder.add_node("input_node", input_node)
builder.add_node("output_node", output_node)
builder.add_node("llm_node", llm_node)
builder.add_node("tool_node", tool_node)
builder.add_node("summerize_node", summerize_node)
builder.add_node("degrade_node", degrade_node)
builder.add_edge(START, "input_node")
builder.add_edge("output_node", END)
builder.add_edge("degrade_node", "llm_node")
builder.add_edge("summerize_node", "degrade_node")


builder.add_conditional_edges(
    "llm_node",
    tool_condition_node,
    {
        "tools": "tool_node",  # 需要工具跳到工具调用节点
        END: "output_node",  # 如果不需要调用工具，直接跳到输出节点
    },
)

builder.add_conditional_edges(
    "input_node", summerize_condition_node, {"summerize": "summerize_node", END: "degrade_node"}
)

builder.add_conditional_edges(
    "tool_node", summerize_condition_node, {"summerize": "summerize_node", END: "degrade_node"}
)


# 3. 定义异步初始化函数 (替代原来的直接编译)
async def initialize_graph() :

    logger.info(" 正在初始化")

    _db_conn = await aiosqlite.connect(data_dir() / "minicodex_checkpointer.db")  # ★ 独立文件，不再和业务库混用

    checkpointer = AsyncSqliteSaver(_db_conn)

    await checkpointer.setup()  # ★ 确保其内部表初始化（原代码从没调过，之前靠共用文件里的旧表侥幸工作）

    graph = builder.compile(checkpointer=checkpointer)
    db = DataBase()
    model_service = modelService(modelMapper(db))
    try:
        model_service.old_settings()
    except Exception as e:
        logger.warning(f" 读取生成参数失败，使用默认值: {e}")
    try:
        model = model_service.old_choose_model()
        logger.info(f" 模型选择 {model}")
    except Exception as e:
        pass
    finally:
        db.conn.close()  # 确保数据库连接关闭，避免资源泄漏
    logger.info(" LangGraph 和 AsyncSqliteSaver 初始化成功！")
    return graph,_db_conn


# 4. 定义清理函数
async def close_graph(app:FastAPI):
    _db_conn=app.state.db_conn
    if _db_conn:
        await _db_conn.close()
        logger.info(" LangGraph 数据库连接已关闭")
