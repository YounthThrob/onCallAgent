"""知识检索工具（全异步，支持租户隔离 HybridRetriever 与相关性阈值兜底）"""

from typing import List, Tuple

from langchain_core.documents import Document
from langchain_core.tools import tool
from loguru import logger

from app.config import config
from app.services.hybrid_retriever import hybrid_retriever


@tool(response_format="content_and_artifact")
async def retrieve_knowledge(query: str, tenant_id: str = "default") -> Tuple[str, List[Document]]:
    """从租户知识库中混合检索相关运维 SOP 与经验文档。

    Args:
        query: 查询问题或错误码/告警特征
        tenant_id: 租户标识（生产环境由 ToolGateway 强制覆盖）

    Returns:
        Tuple[str, List[Document]]: (格式化上下文文本, 命中的文档列表)
    """
    try:
        logger.info(f"知识检索工具被调用(异步 Hybrid): tenant='{tenant_id}', query='{query}'")
        chunks = await hybrid_retriever.retrieve(
            tenant_id=tenant_id,
            query=query,
            top_k=config.rag_top_k,
        )
        docs = [c.document for c in chunks]
        if not docs:
            logger.info("未命中达到相关性阈值的知识库文档")
            return "没有找到相关度足够高的知识库信息。", []

        context = format_docs(docs)
        logger.info(f"混合检索命中 {len(docs)} 个相关文档")
        return context, docs
    except Exception as e:
        logger.error(f"知识检索工具调用失败: {e}")
        return f"检索知识时发生错误: {str(e)}", []


def format_docs(docs: List[Document]) -> str:
    """格式化文档列表为上下文文本"""
    formatted_parts = []

    for i, doc in enumerate(docs, 1):
        metadata = doc.metadata
        source = metadata.get("_file_name", "未知来源")
        headers = [metadata[key] for key in ["h1", "h2", "h3"] if metadata.get(key)]
        header_str = " > ".join(headers) if headers else ""

        formatted = f"【参考资料 {i}】"
        if header_str:
            formatted += f"\n标题: {header_str}"
        formatted += f"\n来源: {source}"
        formatted += f"\n内容:\n{doc.page_content}\n"
        formatted_parts.append(formatted)

    return "\n".join(formatted_parts)
