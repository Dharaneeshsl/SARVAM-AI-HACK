"""Connects a call engine to live audio: Sarvam speech in, fixed phrases out."""

import asyncio
import logging
import re
import sys
import time

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    BotSpeakingFrame, BotStartedSpeakingFrame, EndFrame, Frame, LLMContextFrame, StartFrame, TTSSpeakFrame,
    UserSpeakingFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMUserAggregator, LLMUserAggregatorParams
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.turns.user_mute import MuteUntilFirstBotCompleteUserMuteStrategy
from pipecat.workers.runner import WorkerRunner

from .config import Settings
from .engine import CallEngine, Say
from .sarvam import LANGS, Sarvam

log = logging.getLogger("callpilot.voice")
logger.remove()
logger.add(sys.stderr, level="WARNING")  # Pipecat's debug log includes what people say on calls
VOICES = {"ta": "arun_ta_customer", "hi": "shubh_hi_customer", "en": "deven_en_conversation"}


class Brain(FrameProcessor):
    """Sits where a chat model would, and passes each finished turn to the engine."""

    def __init__(self, engine: CallEngine):
        super().__init__()
        self.engine = engine
        self._seen = 0
        self._turns: asyncio.Queue[str] = asyncio.Queue()
        self._stopped_at: float | None = None
        self._jobs: list[asyncio.Task] = []
        self.on_end = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            msgs = [m for m in frame.context.get_messages() if isinstance(m, dict) and m.get("role") == "user"]
            text = " ".join(m["content"] if isinstance(m["content"], str) else
                            " ".join(p.get("text", "") for p in m["content"]) for m in msgs[self._seen:])
            self._seen = len(msgs)
            if text.strip():
                self._turns.put_nowait(text.strip())
            return
        if isinstance(frame, (BotSpeakingFrame, UserSpeakingFrame, UserStartedSpeakingFrame)):
            self.engine.touch()
        if isinstance(frame, UserStoppedSpeakingFrame):
            self._stopped_at = time.monotonic()
        elif isinstance(frame, BotStartedSpeakingFrame) and self._stopped_at:
            ms = round((time.monotonic() - self._stopped_at) * 1000)
            self._stopped_at = None
            self.engine.db.event(self.engine.task_id, self.engine.cid, "latency", {"ms": ms})
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame) and not self._jobs:
            self._jobs = [self.create_task(self._listen()), self.create_task(self._tick())]

    async def cleanup(self):
        await super().cleanup()
        for j in self._jobs:
            await self.cancel_task(j)
        self._jobs = []

    async def _listen(self):
        while True:
            text = await self._turns.get()
            while not self._turns.empty():
                text += " " + self._turns.get_nowait()
            await self.speak(await self.engine.on_business(text))

    async def _tick(self):
        while True:
            await asyncio.sleep(1)
            await self.speak(self.engine.tick())

    async def speak(self, out: list[Say]):
        for s in out:
            f = TTSSpeakFrame(s.text, append_to_context=False)
            if s.firm:
                f.interruptible = False
            await self.push_frame(f)
        if self.engine.ended and self.on_end:
            done, self.on_end = self.on_end, None
            await done()


class CallSession:
    def __init__(self, engine: CallEngine, sarvam: Sarvam, settings: Settings):
        self.engine, self.sarvam, self.s = engine, sarvam, settings
        self.brain = Brain(engine)
        self.worker: PipelineWorker | None = None

    async def run(self, transport, phone: bool):
        t, rate = self.engine.t, 8000 if phone else 16000
        lang = self.engine.lang
        stt = SarvamRealtimeSTTService(
            api_key=self.s.sarvam_api_key,
            keyterms=[x[:64] for x in (t["business"], t["service"], t["user_name"]) if x],
            settings=SarvamRealtimeSTTService.Settings(model="saaras:v4", language=None, stream_type="fast", mode="transcribe",
                                                       silence_duration_ms=500),
        )
        tts = SarvamTTSService(
            api_key=self.s.sarvam_api_key, sample_rate=rate,
            settings=SarvamTTSService.Settings(model="bulbul:v4-flash", voice=VOICES[lang], language=LANGS[lang]),
        )
        listener = LLMUserAggregator(LLMContext(), params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(), user_mute_strategies=[MuteUntilFirstBotCompleteUserMuteStrategy()]))
        self.worker = PipelineWorker(
            Pipeline([transport.input(), stt, listener, self.brain, tts, transport.output()]),
            params=PipelineParams(audio_in_sample_rate=rate, audio_out_sample_rate=rate, enable_metrics=False),
            enable_rtvi=False, idle_timeout_secs=self.s.max_call_seconds + 60, cancel_runner_on_idle_timeout=True,
        )
        self.brain.on_end = lambda: self.worker.queue_frame(EndFrame())

        @transport.event_handler("on_client_connected")
        async def connected(_t, _c):
            self.engine.started = self.engine.now()
            await self.brain.speak(self.engine.start())

        @transport.event_handler("on_client_disconnected")
        async def disconnected(_t, _c):
            self.engine.hung_up()
            await self.worker.cancel(reason="disconnected")

        @self.worker.event_handler("on_pipeline_error")
        async def failed(_w, frame):
            log.error("call %s: %s", self.engine.cid, frame.error)
            self.engine.db.event(self.engine.task_id, self.engine.cid, "warning", {"message": "The voice service reported a problem"})

        translator = asyncio.create_task(self._translate())
        runner = WorkerRunner(handle_sigint=False)
        try:
            await runner.add_workers(self.worker)
            await runner.run()
        finally:
            self.engine.hung_up("connection_lost")
            await asyncio.sleep(0.1)
            translator.cancel()

    async def _translate(self):
        """Adds English under what the business says. Nothing in the call depends on it."""
        q: asyncio.Queue = asyncio.Queue()
        ears = self.engine.db.listeners.setdefault(self.engine.task_id, set())
        ears.add(q)

        async def one(e):
            text = e["data"]["text"]
            lang = "ta" if re.search(r"[\u0b80-\u0bff]", text) else "hi" if re.search(r"[\u0900-\u097f]", text) else None
            if lang:
                try:
                    self.engine.db.event(e["task_id"], e["call_id"], "translation",
                                         {"of": e["id"], "text": await self.sarvam.to_english(text, lang)})
                except Exception as err:
                    log.info("translation skipped: %s", err)
        jobs = set()
        try:
            while True:
                e = await q.get()
                if e["type"] in ("business", "question"):
                    j = asyncio.create_task(one(e))
                    jobs.add(j)
                    j.add_done_callback(jobs.discard)
        finally:
            ears.discard(q)


def warm_up():
    """Loads the audio models now, so the first caller does not wait for them."""
    SileroVADAnalyzer()
