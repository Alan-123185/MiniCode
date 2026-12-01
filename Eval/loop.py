"""
这个函数用来作为Eval调用agent的入口
传入路径，agent临时设置为默认用自由飞行模式
"""
import json
import os
import asyncio
import uuid
import httpx
from datasets import load_dataset
from loguru import logger

from Eval.Prompt import PROMPT
from Eval.callRequest import CallRequest, problemInfo, resultInfo
from config.data import settings
from requestcommon.chatRequest import ChatRequest
from requestcommon.workplaceRequest import WorksplaceRequest


USER_ID:str = "user_local"
MODEL_NAME:str = "MiniCode"


def repo_path(instance_id: str) -> str:
    """每个 instance 一个固定目录（不用时间戳），保证 ready_repo 与 main 拿到同一个路径"""
    return f"D:/testMiniCode/{instance_id}"


"""instance_id -> docker 镜像名，由 get_problem_list 填充"""
IMAGE_BY_INSTANCE: dict[str, str] = {}

async def call_agent(payload:CallRequest):
    base_url="http://127.0.0.1:8000/MiniCode/chat"
    #调用这个接口实现给agent发配任务
    base_prompt=PROMPT
    try:
        async with httpx.AsyncClient(
                base_url=base_url, timeout=httpx.Timeout(1000, connect=5), trust_env=False
        ) as client:
            await client.post("http://127.0.0.1:8000/MiniCode/workplace", json=WorksplaceRequest(workplace=payload.path,user_id=USER_ID,session_id=payload.session_id).model_dump())
            await client.post(f"http://127.0.0.1:8000/MiniCode/chat", json=ChatRequest(message=base_prompt+payload.message,user_id=USER_ID,session_id=payload.session_id).model_dump())
    except Exception as e:
        logger.error(f"产生错误{e}")
        raise

"""
拿到题集
"""
async def get_problem_list(run_id:str) -> list[problemInfo]:
    dataset = load_dataset(
        "SWE-bench/SWE-bench_Verified",
        split="test"
    )
    tasks = dataset.select(range(3,10))   # 这里为了测试方便，只取前10个任务，后续可以改成全部
    ret:list[problemInfo] = []
    for data in tasks:
        IMAGE_BY_INSTANCE[data["instance_id"]+"_"+run_id] = data["image"]
        ret.append(problemInfo(instance_id=data["instance_id"],
                               repo=data["repo"],
                               base_commit=data["base_commit"],
                               problem_statement=data["problem_statement"]
                               ))
    return ret


"""
把工作区恢复到 base_commit：丢弃 agent 改过的文件，并删掉 agent 新增的未跟踪文件/目录
"""
async def reset_repo(repo_path: str, commit: str) -> None:
    for args in (("reset", "--hard", commit), ("clean", "-fd")):
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=repo_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        _, stderr = await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace"))


"""
这个函数用来整理agent的最终结果，主要是得到git diff
"""
async def manage_output(repo_path: str) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        "add",
        "-N",
        "--",
        ".",
        ":(exclude).MiniCode",
        cwd=repo_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(stderr.decode("utf-8", errors="replace"))

    proc = await asyncio.create_subprocess_exec(
        "git",
        "diff",
        "HEAD",
        "--no-color",
        "--",
        ".",
        ":(exclude).MiniCode",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )

    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(stderr.decode("utf-8", errors="replace"))

    return stdout.decode("utf-8")


"""
把宿主机 Windows 路径转成 WSL 内可见的路径：D:/testMiniCode/x -> /mnt/d/testMiniCode/x
docker 跑在 WSL 里，挂载源必须用 WSL 视角的路径
"""
def to_wsl_path(path: str) -> str:
    drive, rest = path.split(":", 1)
    return f"/mnt/{drive.lower()}{rest}"


"""
为一道题启动 SWE-bench 容器：把宿主机工作区挂到镜像的 /testbed，agent 的命令在容器内执行
"""
async def start_container(session_id: str, path: str) -> None:
    image = IMAGE_BY_INSTANCE[session_id]
    await _docker(
        "run", "-d", "--name", session_id, "-v", f"{to_wsl_path(path)}:/testbed", image, "tail", "-f", "/dev/null"
    )



async def prepare_astropy(session_id: str) -> None:
    """在挂载后的源码中检查扩展，必要时使用题目镜像的 Python 重新编译。"""
    exec_args = ("exec", "-w", "/testbed", session_id, "bash", "-lc")
    check_import = "python -c 'from astropy.time import Time'"
    try:
        await _docker(*exec_args, check_import)
        return
    except RuntimeError:
        logger.info(f"{session_id} 无法导入挂载目录中的 Astropy，开始编译扩展")

    # 旧版 Astropy 的构建脚本依赖镜像中 setuptools 提供的接口。
    # 约束 pip 的隔离构建环境，避免构建时升级到不兼容的版本。
    script = f"""set -euo pipefail
            constraints=$(mktemp)
            trap 'rm -f "$constraints"' EXIT
            python -m pip list --disable-pip-version-check --format=freeze | grep -i '^setuptools==' > "$constraints"
            PIP_CONSTRAINT="$constraints" python -m pip install --disable-pip-version-check --no-deps --editable .
            {check_import}
            """
    await _docker(*exec_args, script)


"""
跑完一道题后销毁容器（容器不存在时忽略，避免掩盖真正的异常）
"""
async def stop_container(session_id: str) -> None:
    try:
        await _docker("rm", "-f", session_id)
    except Exception as e:
        logger.warning(f"{session_id} 容器清理失败: {e}")


async def _docker(*args: str) -> None:
    # docker daemon 在 WSL 发行版内，Windows 侧的 docker CLI 连不上，统一经 wsl 转发
    proc = await asyncio.create_subprocess_exec(
        "wsl", "-d", settings.SANDBOX_WSL_DISTRO, "--exec", "docker",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(stderr.decode("utf-8", errors="replace"))




async def main(pro_list:list[problemInfo], run_id: str) -> list[resultInfo]:
    ret_list:list[resultInfo] = []

    for pro in pro_list:
        path=repo_path(pro.instance_id)
        session_id = pro.instance_id + "_" + run_id
        try:
            # 每轮开始前先复位，防止上一题的改动残留在工作区
            await reset_repo(repo_path=path, commit=pro.base_commit)
            await start_container(session_id=session_id, path=path)
            if pro.repo == "astropy/astropy":
                try:
                    await prepare_astropy(session_id)
                except (RuntimeError, OSError) as e:
                    logger.error(f"{session_id} 环境准备失败，跳过该题: {e}")
                    continue

            await call_agent(payload=CallRequest(session_id=session_id,message=pro.problem_statement,path=path))
            diff_text=await manage_output(repo_path=path)
            ret_list.append(resultInfo(instance_id=pro.instance_id,model_patch=diff_text,model_name_or_path=MODEL_NAME))
        except Exception as e:
            logger.error(f"{session_id} 处理失败: {e}")
            diff_text = await manage_output(repo_path=path)
            ret_list.append(resultInfo(instance_id=pro.instance_id,model_patch=diff_text,model_name_or_path=MODEL_NAME))
        finally:
            await stop_container(session_id=session_id)
    return ret_list


async def ready_repo(pro_list:list[problemInfo]):
    async def _add_repo(instance_id: str, repo: str, commit: str):
        path = repo_path(instance_id)

        # 如果还没有 Git 仓库，就执行克隆
        if not os.path.exists(os.path.join(path, ".git")):
            os.makedirs(os.path.dirname(path), exist_ok=True)

            proc = await asyncio.create_subprocess_exec(
                "git",
                "clone",
                f"https://github.com/{repo}.git",
                path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            _, stderr = await proc.communicate()

            if proc.returncode != 0:
                raise RuntimeError(stderr.decode("utf-8", errors="replace"))

        # 克隆完成，或者仓库原本就存在，现在切换 commit
        proc = await asyncio.create_subprocess_exec(
            "git",
            "checkout",
            commit,
            cwd=path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        _, stderr = await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace"))


    #按照instance_id顺序依次clone repo并checkout到指定commit，保证ready_repo与main拿到同一个路径
    for pro in pro_list:
        await _add_repo(pro.instance_id, pro.repo, pro.base_commit)

run_id=uuid.uuid4().hex
# #先利用ready_repo函数把所有的repo都clone下来并checkout到指定commit
pro_list=asyncio.run(get_problem_list(run_id))
asyncio.run(ready_repo(pro_list))

json_list=asyncio.run(main(pro_list, run_id))
output_path = os.path.join(
    os.path.dirname(__file__),
    "predictions.jsonl"
)
os.makedirs(os.path.dirname(output_path), exist_ok=True)
with open(output_path, "w", encoding="utf-8") as f:
    for result in json_list:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")

