"""Continues a reply the provider paused partway, as it may during a long hosted web search."""

from langchain.agents.middleware import AgentMiddleware, ModelResponse
from langchain_core.messages import AIMessage

# Each resume sends the paused reply back as it came; a reply still paused after these ends as it is.
RESUMES = 3


def paused(message) -> bool:
    return isinstance(message, AIMessage) and message.response_metadata.get("finish_state") == "suspended"


class ResumePaused(AgentMiddleware):
    """Innermost, so the draft keeps the words already streamed and each part is logged as a reply."""

    async def awrap_model_call(self, request, handler):
        response = await handler(request)
        replies = list(response.result)
        for _ in range(RESUMES):
            if not paused(replies[-1]):
                break
            replies += (await handler(request.override(messages=[*request.messages, *replies]))).result
        return ModelResponse(result=replies, structured_response=response.structured_response)
