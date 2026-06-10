from typing import Any, Literal, Optional
from langchain_core.tools import tool
from pydantic import BaseModel

omniclaw_tool = tool


class ToolResult(BaseModel):
    """工具执行结果，Agent 可据此区分不同失败类型并决定下一步动作。"""
    success: bool
    content: str
    error_type: Optional[Literal[
        "permission", "not_found", "timeout", "validation", "execution_error"
    ]] = None

    def to_string(self) -> str:
        if self.success:
            return self.content
        tag = self.error_type or "unknown_error"
        return f"[ERROR|{tag}] {self.content}"


def make_error(error_type: str, message: str) -> str:
    """快速构建结构化错误字符串，不对成功路径返回值做侵入改动。"""
    return ToolResult(success=False, error_type=error_type, content=message).to_string()
