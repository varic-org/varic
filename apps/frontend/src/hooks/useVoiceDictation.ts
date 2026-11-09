import { useCallback, useEffect, useRef, useState } from 'react'
import { devtoolsService } from '../services'
import { isAppBackendHost } from '../utils/runnerStatus'
import { voiceErrorText, voiceGivesUp } from '../utils/voiceError'

export interface VoiceDictation {
  isRecording: boolean
  isTranscribing: boolean
  micError: string | null
  setMicError: (e: string | null) => void
  /** Start (or stop) dictation. Pass the current text so the transcript appends to it. */
  toggle: (currentText: string) => void
}

// Streaming voice-to-text: records via MediaRecorder and transcribes a growing ~2s window
// on the server, calling onUpdate with (base + transcript) each pass so the caller can show
// text building live. Per-session locals + a seq-guard keep the text from jumping backwards;
// offline / 401 / lost-connection surface via micError. Reused by the chat composer and the
// feedback widget (chat currently keeps its own inline copy — unify later).
export function useVoiceDictation(onUpdate: (text: string) => void): VoiceDictation {
  const [isRecording, setIsRecording] = useState(false)
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [micError, setMicError] = useState<string | null>(null)
  const baseTextRef = useRef('')
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const onUpdateRef = useRef(onUpdate)
  onUpdateRef.current = onUpdate

  const toggle = useCallback((currentText: string) => {
    if (isRecording) {
      const mr = mediaRecorderRef.current
      mediaRecorderRef.current = null
      setIsRecording(false)
      if (mr) {
        setIsTranscribing(true)
        mr.stop()
      } else {
        streamRef.current?.getTracks().forEach(t => t.stop())
        streamRef.current = null
      }
      return
    }
    setMicError(null)
    if (typeof navigator !== 'undefined' && navigator.onLine === false && !isAppBackendHost()) {
      setMicError('You appear to be offline. Voice transcription needs an internet connection.')
      return
    }
    baseTextRef.current = currentText.trimEnd()
    navigator.mediaDevices.getUserMedia({ audio: true })
      .then(stream => {
        const chunks: Blob[] = []
        let inFlight = false
        let seq = 0
        let applied = 0
        const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : ''
        const mr = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
        mediaRecorderRef.current = mr
        streamRef.current = stream

        const releaseStream = () => {
          stream.getTracks().forEach(t => t.stop())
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
        const runPass = (final: boolean) => {
          if (!final && inFlight) return
          if (!chunks.length) { if (final) { releaseStream(); setIsTranscribing(false) } return }
          const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' })
          const mySeq = ++seq
          if (!final) inFlight = true
          devtoolsService.transcribe(blob)
            .then(text => {
              if (mySeq <= applied) return
              applied = mySeq
              setMicError(null)
              const seg = text.trim()
              const base = baseTextRef.current
              onUpdateRef.current(seg ? (base ? `${base} ${seg}` : seg) : base)
            })
            .catch(err => {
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
        mr.start(2000)
        setIsRecording(true)
      })
      .catch(() => setMicError('Microphone permission denied. Please allow microphone access in your settings.'))
  }, [isRecording])

  useEffect(() => {
    return () => {
      const mr = mediaRecorderRef.current
      if (mr) {
        mr.onstop = null
        mr.ondataavailable = null
        try { mr.stop() } catch { /* already stopped */ }
      }
      streamRef.current?.getTracks().forEach(t => t.stop())
    }
  }, [])

  return { isRecording, isTranscribing, micError, setMicError, toggle }
}
