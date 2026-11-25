"""Use the local coding proxy's OpenAI Responses route in staging."""

import asyncio
import os
from typing import Any

import httpx
import instructor
from openai import AsyncOpenAI
from pydantic import BaseModel

from cognee.infrastructure.llm.exceptions import raise_if_budget_exhausted
from cognee.infrastructure.llm.structured_output_framework.litellm_instructor.llm.openai.adapter import (
    OpenAIAdapter,
)
from cognee.modules.observability.get_observe import get_observe
from cognee.shared.rate_limiting import llm_rate_limiter_context_manager


observe = get_observe()


class CPWResponsesAdapter(OpenAIAdapter):
    """Keep Cognee's LLM interface while sending all completions to Responses."""

    supports_answer_streaming = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        requested_mode = kwargs.get("instructor_mode")
        if requested_mode and requested_mode.lower() != "responses_tools":
            raise ValueError("Coding proxy requires LLM_INSTRUCTOR_MODE=responses_tools")
        # The parent initializes the shared LLM settings. Its LiteLLM client is
        # replaced below; LiteLLM's chat endpoint is not served by this proxy.
        kwargs["instructor_mode"] = None
        super().__init__(*args, **kwargs)
        if not self.endpoint:
            raise ValueError("Coding proxy requires LLM_ENDPOINT")
        self.deadline_seconds = float(os.getenv("PGGRAPH_CPW_DEADLINE_SECONDS", "25"))
        if not 1 <= self.deadline_seconds <= 60:
            raise ValueError("PGGRAPH_CPW_DEADLINE_SECONDS must be between 1 and 60")
        self.sdk_timeout_seconds = float(os.getenv("PGGRAPH_CPW_SDK_TIMEOUT_SECONDS", "24"))
        if not 1 <= self.sdk_timeout_seconds < self.deadline_seconds:
            raise ValueError(
                "PGGRAPH_CPW_SDK_TIMEOUT_SECONDS must be at least 1 and below "
                "PGGRAPH_CPW_DEADLINE_SECONDS"
            )
        self.instructor_mode = instructor.Mode.RESPONSES_TOOLS.value
        # The Cognee retry policy has a 240s minimum. A stalled proxy call
        # must instead release the per-dataset coordinator before the API's
        # 150s client and PostgreSQL's 120s statement deadlines.
        self.responses_client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.endpoint,
            # Keep the SDK timeout below the end-to-end deadline so the
            # coordinator is always released after a slow proxy call.
            timeout=httpx.Timeout(self.sdk_timeout_seconds, connect=5),
            max_retries=0,
        )
        self.aclient = instructor.from_openai(
            self.responses_client, mode=instructor.Mode.RESPONSES_TOOLS
        )

    async def acreate_str_output(
        self, text_input: str, system_prompt: str, **kwargs: Any
    ) -> str:
        options = dict(kwargs)
        options.pop("temperature", None)
        options.pop("top_p", None)
        if "max_tokens" in options:
            options["max_output_tokens"] = options.pop("max_tokens")
        options.setdefault("max_output_tokens", self.max_completion_tokens)
        async with asyncio.timeout(self.deadline_seconds):
            async with llm_rate_limiter_context_manager():
                response = await self.responses_client.responses.create(
                    model=self.model,
                    input=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": text_input},
                    ],
                    store=False,
                    **options,
                )
        if not response.output_text:
            raise ValueError("Coding proxy returned no plain-text answer")
        return response.output_text

    @observe(as_type="generation")
    async def acreate_structured_output(
        self, text_input: str, system_prompt: str, response_model: type[BaseModel | str],
        **kwargs: Any,
    ) -> BaseModel | str:
        options = {**self.llm_args, **kwargs}
        if response_model is str:
            return await self.acreate_str_output(text_input, system_prompt, **options)
        options.pop("temperature", None)
        options.pop("top_p", None)
        if "max_tokens" in options:
            options["max_output_tokens"] = options.pop("max_tokens")
        options.setdefault("max_output_tokens", self.max_completion_tokens)
        try:
            async with asyncio.timeout(self.deadline_seconds):
                async with llm_rate_limiter_context_manager():
                    return await self.aclient.chat.completions.create(
                        model=self.model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": text_input},
                        ],
                        response_model=response_model,
                        max_retries=1,
                        store=False,
                        **options,
                    )
        except Exception as error:
            raise_if_budget_exhausted(error)
            raise
