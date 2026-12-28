import base64
import struct
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from adapter.session_state import SessionState
from adapter.turn_coordinator import TurnCoordinator


def chunk(seq, samples):
    return {
        "type": "audio-stream-chunk",
        "stream_id": "mic",
        "seq": seq,
        "audio_base64": base64.b64encode(struct.pack("<2h", *samples)).decode(),
    }


class BargeInTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.turn = TurnCoordinator(
            session_state=SessionState(client_uid="test"),
            runtime_state=SimpleNamespace(),
            media_service=AsyncMock(),
            chat_buffer=Mock(),
            speaker_name="test",
            convert_message=Mock(),
            build_message_object=lambda text, raw_message: SimpleNamespace(
                message_str=text, raw_message=raw_message
            ),
            handle_frontend_compat=AsyncMock(),
            refresh_runtime_settings=Mock(),
            send_current_model_and_conf=AsyncMock(),
            send_json=AsyncMock(),
            build_platform_event=Mock(),
            commit_event=Mock(),
            ensure_vad_engine=Mock(),
        )
        self.transcribe = AsyncMock(return_value="hello")
        self.turn.speech_ingress._transcribe_audio = self.transcribe

    async def test_confirmed_speech_interrupts_reply_but_keeps_initial_frames(self):
        self.turn.session_state.mark_playing()
        send = self.turn.handle_msg
        await send({"type": "audio-stream-start", "stream_id": "mic"})
        await send(chunk(0, [1, 2]))
        # MicVAD confirms speech after the stream has already started.
        with patch("adapter.turn_coordinator.active_event_registry") as registry:
            registry.request_agent_stop_all.return_value = registry.stop_all.return_value = 1
            await send({"type": "interrupt-signal"})
            registry.request_agent_stop_all.assert_called_once()
            registry.stop_all.assert_called_once()
        await send(chunk(1, [3, 4]))
        await send({"type": "audio-stream-end", "stream_id": "mic"})
        self.transcribe.assert_awaited_once()
        np.testing.assert_array_equal(
            self.transcribe.await_args.args[0], np.array([1, 2, 3, 4]) / 32768
        )

    async def test_explicit_mic_cancel_discards_stream(self):
        send = self.turn.handle_msg
        await send({"type": "audio-stream-start", "stream_id": "mic"})
        await send(chunk(0, [1, 2]))
        await send({"type": "audio-stream-interrupt", "stream_id": "mic"})
        await send({"type": "audio-stream-end", "stream_id": "mic"})
        self.transcribe.assert_not_awaited()
