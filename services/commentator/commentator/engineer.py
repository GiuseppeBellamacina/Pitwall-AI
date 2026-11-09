"""Race engineer role: tool-calling LLM answer, with the offline rule-based fallback when the breaker is open."""

import json
import time

from commentator import prompts, tools
from commentator.config import HEARTBEAT, MODEL
from commentator.llm import breaker, clean, llm


def answer(question: str, history: list[dict] | None = None) -> tuple[str, str]:
    """Race-engineer answer: tool-calling LLM loop, offline fallback when the breaker is open."""
    fns = {f.__name__: f for f in tools.TOOLS}

    def agent():
        msgs = [
            {"role": "system", "content": f"{prompts.ENGINEER}\n\n{prompts.engineer_context()}"},
            *(history or []),
            {"role": "user", "content": question},
        ]
        deadline = time.time() + 90  # total budget: the loop also feeds the heartbeat and the state consumer
        for _ in range(5):
            HEARTBEAT.touch()
            if time.time() > deadline:
                break
            msg = llm.chat(
                model=MODEL, messages=msgs, tools=tools.TOOLS, think=False, options={"temperature": 0.2, "num_predict": 250}
            ).message
            if not msg.tool_calls:
                return clean(msg.content), "llm"
            msgs.append(msg)
            for call in msg.tool_calls:
                fn = fns.get(call.function.name)
                try:
                    out = fn(**call.function.arguments) if fn else {"error": "tool sconosciuto"}
                except Exception as e:  # bad arguments from the model: let it correct itself, do not open the breaker
                    out = {"error": repr(e)}
                msgs.append({"role": "tool", "content": json.dumps(out, ensure_ascii=False), "tool_name": call.function.name})
        return "Non sono riuscito a completare l'analisi.", "llm"

    return breaker.call(agent, lambda: (prompts.offline_answer(question), "template"))
