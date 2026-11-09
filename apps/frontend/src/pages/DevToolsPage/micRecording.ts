// Voice input, lifted to the shell so a recording survives a tab / stream / view
// switch (ChatTab and Home both unmount underneath it). Self-contained: it owns the
// MediaRecorder, the streaming transcription passes and the unmount cleanup, and needs
// nothing from the rest of the page.
//
// Bodies are the pre-split code from DevToolsPage, unchanged. The hook is called at the
// exact point the component declared `isRecording`, so its cleanup effect keeps its
// original position in the effect order.

import { useCallback, useEffect, useRef, useState } from 'react'
import { devtoolsService } from '../../services'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { voiceErrorText, voiceGivesUp } from '../../utils/voiceError'

/** `where`: the composer on screen. A sentence raised in one is not shown in the next. */
function useMicRecording(where: string) {
  // ─── Mic state lifted here so recording survives tab switches ──────────────
  const [isRecording, setIsRecording]       = useState(false)
  const [micError, setMicError]             = useState<string | null>(null)
  const [isTranscribing, setIsTranscribing] = useState(false)
  // committedTextRef holds the input text captured when recording started, so the
  // transcript is appended to it (not overwritten) when it comes back
  const committedTextRef                    = useRef('')
  const mediaRecorderRef                    = useRef<MediaRecorder | null>(null)
  const streamRef                           = useRef<MediaStream | null>(null)
  // Stable ref to ChatTab's setInput so the transcription result can update the textarea
  const chatSetInputRef                     = useRef<((text: string) => void) | null>(null)

  useEffect(() => { setMicError(null) }, [where])

  const handleToggleRecording = useCallback((currentInput: string) => {
    if (isRecording) {
      // ── Stop → the recorder's onstop runs the FINAL transcription pass ───────
      const mr = mediaRecorderRef.current
      mediaRecorderRef.current = null
      setIsRecording(false)
      if (mr) {
        setIsTranscribing(true)   // brief "Transcribing…" until the last pass lands
        mr.stop()                 // flushes the final chunk + fires onstop
      } else {
        streamRef.current?.getTracks().forEach(t => t.stop())
        streamRef.current = null
      }
    } else {
      // ── Start → STREAM: transcribe a growing window every ~2s for live text ──
      setMicError(null)
      if (typeof navigator !== 'undefined' && navigator.onLine === false && !isAppBackendHost()) {
        // Offline guard: the mic button is already disabled with a tooltip explaining
        // why (Composer), so this is just a belt-and-suspenders no-op.
        return
      }
      committedTextRef.current = currentInput.trimEnd()
      navigator.mediaDevices.getUserMedia({ audio: true })
        .then(stream => {
          // Per-session LOCALS so a rapid stop→start can't cross-contaminate.
          const chunks: Blob[] = []       // cumulative fragments (chunk[0] holds the header)
          let inFlight = false            // ≤1 streaming pass at a time (throttle)
          let seq = 0                     // request id — only a NEWER result may win
          let applied = 0
          const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
            ? 'audio/webm;codecs=opus'
            : ''
          const mr = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
          mediaRecorderRef.current = mr
          streamRef.current = stream

          const releaseStream = () => {
            stream.getTracks().forEach(t => t.stop())        // stop ONLY this session
            if (streamRef.current === stream) streamRef.current = null
          }

          // Stop for good, with no final pass: the mic is released and the button is idle.
          const giveUp = () => {
            mr.ondataavailable = null
            mr.onstop = null
            try { mr.stop() } catch { /* already stopped */ }
            releaseStream()
            if (mediaRecorderRef.current === mr) { mediaRecorderRef.current = null; setIsRecording(false) }
          }

          // Transcribe everything captured so far. `final` = the pass fired on stop.
          const runPass = (final: boolean) => {
            if (!final && inFlight) return                    // a pass is already running
            if (!chunks.length) { if (final) { releaseStream(); setIsTranscribing(false) } return }
            const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' })
            const mySeq = ++seq
            if (!final) inFlight = true
            devtoolsService.transcribe(blob)
              .then(text => {
                if (mySeq <= applied) return                 // a newer pass already won
                applied = mySeq
                setMicError(null)                            // a good pass clears a prior blip
                const seg = text.trim()
                const base = committedTextRef.current
                // Replace the live portion each pass (Whisper may revise earlier words).
                chatSetInputRef.current?.(seg ? (base ? `${base} ${seg}` : seg) : base)
              })
              .catch(err => {
                // Surface what won't self-heal at once (auth, connection, speech-to-text not
                // installed); swallow other server blips mid-stream — the next pass retries.
                const text = voiceErrorText(err, final, isAppBackendHost())
                if (text) setMicError(text)
                if (!final && voiceGivesUp(err)) giveUp()
              })
              .finally(() => {
                if (!final) inFlight = false
                if (final) { releaseStream(); setIsTranscribing(false) }
              })
          }

          mr.ondataavailable = e => { if (e.data.size) chunks.push(e.data); runPass(false) }
          mr.onstop = () => runPass(true)

          mr.start(2000)   // emit a fragment (and stream a pass) every ~2s
          setIsRecording(true)
        })
        .catch(() => {
          setMicError('Microphone permission denied. Please allow microphone access in your settings.')
        })
    }
  }, [isRecording])

  // Cleanup on page unmount — detach handlers so a stop() mid-recording can't fire
  // transcription against an unmounted component
  useEffect(() => {
    return () => {
      const mr = mediaRecorderRef.current
      if (mr) {
        mr.onstop = null
        mr.ondataavailable = null
        try { mr.stop() } catch { /* already stopped */ }
      }
      streamRef.current?.getTracks().forEach(track => track.stop())
    }
  }, [])

  return {
    isRecording, micError, setMicError, isTranscribing, committedTextRef,
    chatSetInputRef, handleToggleRecording,
  }
}

export { useMicRecording }
