"""Only this worker reads AgentScope native state. The next action is an intent."""

import base64
import json

from agentscope.event import CustomEvent
from agentscope.message import TextBlock
from agentscope.sop import (
    SOP,
    SOPEngine,
    SOPPhase,
    SOPRunState,
    SOPStepBase,
    VerificationResult,
)

ROLE = "sop"


class ExternalStep(SOPStepBase):
    def __init__(self, index, name, receipt):
        super().__init__(name, "Await the adapter receipt", max_attempts=1)
        self.position = index
        self.receipt = receipt

    async def reply_stream(self, inputs, state):
        if self.receipt is None:
            state.phase = SOPPhase.AWAITING
        else:
            if (
                state.phase != SOPPhase.AWAITING
                or self.receipt["index"] != self.position
            ):
                raise ValueError("Receipt does not match waiting step")
            state.submission = [TextBlock(text=self.receipt["digest"])]
            state.verifications.append(
                VerificationResult(passed=True, verifier="read-only receipt")
            )
            state.phase = SOPPhase.COMPLETED
        yield CustomEvent(name="BRIDGE_STEP", value={"index": self.position})


async def move(steps, checkpoint, receipt=None):
    if not 1 <= len(steps) <= 16 or not all(isinstance(x, str) and x for x in steps):
        raise ValueError("Bad workflow")
    state = (
        SOPRunState.model_validate_json(base64.b64decode(checkpoint, validate=True))
        if checkpoint
        else SOPRunState()
    )
    flow = SOP(
        "bridge-flow/1",
        [ExternalStep(i, name, receipt) for i, name in enumerate(steps)],
    )
    engine = SOPEngine(flow, state=state)
    stream = engine.reply_stream()
    index = None
    try:
        async for event in stream:
            if getattr(event, "name", None) == "BRIDGE_STEP":
                index = event.value["index"]
            if getattr(event, "name", None) == "SOP_STEP_ENDED":
                break
    finally:
        await stream.aclose()
    if index is None:
        raise ValueError("No pending step")
    phase = engine.state.steps[index].phase
    if phase != (SOPPhase.AWAITING if receipt is None else SOPPhase.COMPLETED):
        raise ValueError("Step did not settle")
    raw = json.dumps(engine.state.model_dump(mode="json"), ensure_ascii=False).encode()
    return {
        "index": index,
        "checkpoint": base64.b64encode(raw).decode(),
        "done": engine.phase == SOPPhase.COMPLETED,
        "waiting": phase == SOPPhase.AWAITING,
    }


METHODS = {"move": move}
