"""Use the local coding proxy's OpenAI Responses route in staging."""

import logging
from typing import Any

import instructor
from openai import AsyncOpenAI
from pydantic import BaseModel
from tenacity import before_sleep_log, retry, wait_exponential_jitter

from cognee.infrastructure.llm.exceptions import raise_if_budget_exhausted
from cognee.infrastructure.llm.retry_config import llm_retry_condition, llm_retry_stop_condition
from cognee.infrastructure.llm.structured_output_framework.litellm_instructor.llm.openai.adapter import (
    OpenAIAdapter,
)
from cognee.modules.observability.get_observe import get_observe
from cognee.shared.logging_utils import get_logger
from cognee.shared.rate_limiting import llm_rate_limiter_context_manager


logger = get_logger()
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
        self.instructor_mode = instructor.Mode.RESPONSES_TOOLS.value
        self.responses_client = AsyncOpenAI(api_key=self.api_key, base_url=self.endpoint)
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
    @retry(
        stop=llm_retry_stop_condition,
        wait=wait_exponential_jitter(8, 128),
        retry=llm_retry_condition,
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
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
            async with llm_rate_limiter_context_manager():
                return await self.aclient.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": text_input},
                    ],
                    response_model=response_model,
                    max_retries=self.MAX_RETRIES,
                    store=False,
                    **options,
                )
        except Exception as error:
            raise_if_budget_exhausted(error)
            raise
